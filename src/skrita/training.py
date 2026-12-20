"""Independent heart-rate load/trend methods; no database, UI, or provider calls."""

import math
from bisect import bisect_right
from collections import defaultdict
from datetime import date, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import Field, field_validator, model_validator

from skrita.analysis import active_seconds, valid_dt
from skrita.models import Activity, Model

TRAINING_VERSION = "1.0.0"


class HeartRateProfile(Model):
    effective_from: date
    resting_bpm: float = Field(gt=0, le=300)
    maximum_bpm: float = Field(gt=0, le=300)
    # Retained for future threshold methods; unused by hr_zone_load v1.
    threshold_bpm: float | None = Field(default=None, gt=0, le=300)

    @model_validator(mode="after")
    def ordered(self):
        if self.resting_bpm >= self.maximum_bpm:
            raise ValueError("Resting heart rate must be below maximum heart rate")
        if (
            self.threshold_bpm is not None
            and not self.resting_bpm < self.threshold_bpm <= self.maximum_bpm
        ):
            raise ValueError("Threshold heart rate must be above resting and at most maximum")
        return self


class TrainingPlan(Model):
    timezone: str = "UTC"
    profiles: list[HeartRateProfile] = Field(default_factory=list, max_length=512)
    zone_lower_bounds: tuple[float, float, float, float, float] = (0.5, 0.6, 0.7, 0.8, 0.9)
    zone_weights: tuple[float, float, float, float, float] = (1, 2, 3, 4, 5)
    minimum_hr_coverage: float = Field(default=0.5, gt=0, le=1)
    fitness_days: float = Field(default=42, ge=1, le=3650)
    fatigue_days: float = Field(default=7, ge=1, le=3650)

    @field_validator("timezone")
    @classmethod
    def valid_zone(cls, value):
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError("Unknown reporting timezone") from None
        return value

    @model_validator(mode="after")
    def valid_configuration(self):
        bounds, weights = self.zone_lower_bounds, self.zone_weights
        if not all(0 <= v < 1 for v in bounds) or any(
            b <= a for a, b in zip(bounds, bounds[1:], strict=False)
        ):
            raise ValueError("Five zone lower bounds must strictly increase within [0, 1)")
        if not all(0 < v <= 100 for v in weights) or any(
            b < a for a, b in zip(weights, weights[1:], strict=False)
        ):
            raise ValueError("Five positive zone weights must be nondecreasing and at most 100")
        dates = [p.effective_from for p in self.profiles]
        if len(dates) != len(set(dates)):
            raise ValueError("Only one heart-rate profile may start on a given date")
        self.profiles = sorted(self.profiles, key=lambda p: p.effective_from)
        return self

    def profile_for(self, day: date | None) -> HeartRateProfile | None:
        if day is None:
            return None
        return next((p for p in reversed(self.profiles) if p.effective_from <= day), None)


class TrainingSettingsInput(Model):
    expected_revision: int = Field(ge=0)
    plan: TrainingPlan


class ActivityLoad(Model):
    method: str = "hr_zone_load"
    version: str = TRAINING_VERSION
    local_date: date | None
    profile_from: date | None
    load: float | None = None
    zone_seconds: list[float] = Field(default_factory=lambda: [0.0] * 5)
    below_zone_seconds: float = 0
    above_maximum_seconds: float = 0
    valid_hr_seconds: float = 0
    denominator_seconds: float | None = None
    coverage: float | None = None
    timing_basis: str = "unknown"
    warnings: list[str] = Field(default_factory=list)


def calculate_load(activity: Activity, plan: TrainingPlan) -> ActivityLoad:
    day = activity.start.astimezone(ZoneInfo(plan.timezone)).date() if activity.start else None
    profile = plan.profile_for(day)
    result = ActivityLoad(local_date=day, profile_from=profile.effective_from if profile else None)
    if not activity.start or not activity.end or activity.end <= activity.start:
        result.warnings.append("invalid_activity_bounds")
        return result
    timed = [p.time for p in activity.samples if p.time is not None]
    if any(b <= a for a, b in zip(timed, timed[1:], strict=False)) or any(
        t < activity.start or t > activity.end for t in timed
    ):
        result.warnings.append("invalid_sample_timestamps")
        return result
    elapsed = (activity.end - activity.start).total_seconds()
    denominator = elapsed
    result.timing_basis = "elapsed"
    unusable_pauses = False
    if activity.timer_intervals:
        denominator = active_seconds(activity, activity.start, activity.end)
        result.timing_basis = "timer_events_union"
    else:
        timer = activity.source_summary.get("timer_s")
        if timer is not None:
            if (
                not isinstance(timer, (int, float))
                or not math.isfinite(timer)
                or timer < 0
                or timer > elapsed + 1
            ):
                result.warnings.append("invalid_timer_total")
            elif timer < elapsed - 1:
                # Exposure can be inspected, but absent pause locations cannot
                # justify assigning the observed HR to running timer intervals.
                unusable_pauses = True
                result.warnings.append("unlocated_timer_pauses")
    result.denominator_seconds = denominator
    if denominator <= 0:
        result.warnings.append("no_active_duration")
        return result
    boundaries = (
        [
            profile.resting_bpm + b * (profile.maximum_bpm - profile.resting_bpm)
            for b in plan.zone_lower_bounds
        ]
        if profile
        else []
    )
    for a, b in zip(activity.samples, activity.samples[1:], strict=False):
        if valid_dt(a, b) is None or a.heart_rate_bpm is None or a.heart_rate_bpm <= 0:
            continue
        seconds = active_seconds(activity, a.time, b.time)
        result.valid_hr_seconds += seconds
        if profile is not None:
            index = bisect_right(boundaries, a.heart_rate_bpm) - 1
            if index < 0:
                result.below_zone_seconds += seconds
            else:
                result.zone_seconds[index] += seconds
            if a.heart_rate_bpm > profile.maximum_bpm:
                result.above_maximum_seconds += seconds
    result.coverage = min(1.0, result.valid_hr_seconds / denominator)
    if result.above_maximum_seconds:
        result.warnings.append("heart_rate_above_configured_maximum")
    if result.coverage < plan.minimum_hr_coverage:
        result.warnings.append("insufficient_hr_coverage")
    elif result.coverage < 1 - 1e-9:
        result.warnings.append("partial_hr_coverage")
    if profile is None:
        result.warnings.append("missing_heart_rate_profile")
    elif result.coverage >= plan.minimum_hr_coverage and not unusable_pauses:
        # Never scale partial coverage to a guessed full-activity score.
        result.load = sum(
            s / 60 * w for s, w in zip(result.zone_seconds, plan.zone_weights, strict=True)
        )
    return result


def daily_series(
    entries: list[tuple[date | None, float | None]],
    start: date | None,
    end: date,
    plan: TrainingPlan,
) -> dict:
    """Requested window with all preceding imported history as the initial state."""
    groups = defaultdict(list)
    undated = 0
    for day, value in entries:
        if day is None:
            undated += 1
        elif day <= end:
            groups[day].append(value)
    first = min(groups, default=None)
    start = start or first or end
    if end < start or (end - start).days > 36600:
        raise ValueError("Choose an ordered date window of at most 100 years")
    begin = min(start, first) if first else start
    if (end - begin).days > 36600:
        raise ValueError("Training history exceeds the supported 100-year calculation span")
    fitness = fatigue = 0.0
    history_incomplete = False
    days = []
    current = begin
    while current <= end:
        flags = []
        values = groups.get(current, [])
        missing = sum(value is None for value in values)
        known_load = sum(value for value in values if value is not None)
        if first is None or current < first:
            load = next_fitness = next_fatigue = form = None
            flags.append("before_history")
        else:
            load = None if missing else known_load
            form = fitness - fatigue
            if missing:
                flags.append("incomplete")
                history_incomplete = True
            else:
                fitness += (load - fitness) / plan.fitness_days
                fatigue += (load - fatigue) / plan.fatigue_days
                if not values:
                    flags.append("rest_day")
            next_fitness, next_fatigue = fitness, fatigue
            if (current - first).days < math.ceil(plan.fitness_days):
                flags.append("warm_up")
            if history_incomplete:
                flags.append("history_incomplete")
        if current >= start:
            days.append(
                {
                    "date": current.isoformat(),
                    "load": load,
                    "known_load": known_load,
                    "activity_count": len(values),
                    "incomplete_activity_count": missing,
                    "fitness": next_fitness,
                    "fatigue": next_fatigue,
                    "form": form,
                    "flags": flags,
                }
            )
        if current == end:
            break
        current += timedelta(days=1)
    return {
        "method": "hr_zone_load",
        "version": TRAINING_VERSION,
        "timezone": plan.timezone,
        "first_activity_date": first.isoformat() if first else None,
        "undated_activity_count": undated,
        "rest_day_policy": "assumes_complete_imported_history",
        "days": days,
    }
