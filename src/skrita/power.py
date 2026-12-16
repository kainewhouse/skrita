"""Independent power methods: curve, weighted power, intensity, load and zones.

Pure calculations; no database, UI, or provider calls. ``measure_power`` depends
only on the recording, so results never need recalculating when FTP settings
change: zones, intensity and load are derived from the stored exposure table.
"""

from bisect import bisect_right
from collections import defaultdict
from datetime import date, datetime
from typing import Literal

from pydantic import Field, model_validator

from skrita.analysis import active_seconds, power_blocks, valid_dt
from skrita.models import Activity, Model

POWER_VERSION = "1.0.0"
CURVE_DURATIONS = (
    *(1, 2, 3, 5, 10, 15, 20, 30, 45, 60, 90, 120, 180, 240, 300, 360, 480, 600, 720, 900),
    *(1200, 1800, 2400, 2700, 3600, 5400, 7200, 10800, 14400, 18000, 21600),
)
ROLLING_S = 30
SHORT_WEIGHTED_S = 1200
FTP_TEST_S = 1200
FTP_TEST_FRACTION = 0.95
# An anomaly flag, not a performance prediction: above any plausible sprint.
IMPLAUSIBLE_POWER_W = 2500.0

# Cycling and running power are different quantities from different devices; one
# threshold must never be applied to the other.
SPORT_GROUPS = {
    "cycling": "cycling",
    "indoor_cycling": "cycling",
    "e_cycling": "cycling",
    "running": "running",
    "indoor_running": "running",
}


class FtpProfile(Model):
    effective_from: date
    group: Literal["cycling", "running"] = "cycling"
    ftp_w: float = Field(gt=0, le=1000)


class PowerPlan(Model):
    profiles: list[FtpProfile] = Field(default_factory=list, max_length=512)
    # Lower bounds as fractions of FTP. The first zone starts at zero watts.
    zone_lower_bounds: tuple[float, float, float, float, float, float, float] = (
        *(0.0, 0.55, 0.75, 0.9, 1.05, 1.2, 1.5),
    )
    minimum_power_coverage: float = Field(default=0.5, gt=0, le=1)

    @model_validator(mode="after")
    def valid_configuration(self):
        bounds = self.zone_lower_bounds
        if bounds[0] != 0 or any(b <= a for a, b in zip(bounds, bounds[1:], strict=False)):
            raise ValueError("Seven zone lower bounds must start at 0 and strictly increase")
        if bounds[-1] > 10:
            raise ValueError("Zone lower bounds are fractions of FTP and must be at most 10")
        keys = [(p.group, p.effective_from) for p in self.profiles]
        if len(keys) != len(set(keys)):
            raise ValueError("Only one FTP per sport group may start on a given date")
        self.profiles = sorted(self.profiles, key=lambda p: (p.group, p.effective_from))
        return self

    def profile_for(self, sport: str, day: date | None) -> FtpProfile | None:
        group = SPORT_GROUPS.get(sport)
        if day is None or group is None:
            return None
        return next(
            (p for p in reversed(self.profiles) if p.group == group and p.effective_from <= day),
            None,
        )


class PowerSettingsInput(Model):
    expected_revision: int = Field(ge=0)
    plan: PowerPlan


class CurvePoint(Model):
    duration_s: int
    power_w: float
    start: datetime


class PowerMeasurement(Model):
    """FTP-independent results of one recording."""

    version: str = POWER_VERSION
    curve: list[CurvePoint] = Field(default_factory=list)
    average_power_w: float | None = None
    maximum_power_w: float | None = None
    work_j: float | None = None
    weighted_power_w: float | None = None
    # Seconds covered by complete 30 s windows, the basis of weighted power.
    weighted_seconds: float = 0
    valid_power_seconds: float = 0
    zero_power_seconds: float = 0
    denominator_seconds: float | None = None
    coverage: float | None = None
    timing_basis: str = "unknown"
    # Exposure per recorded wattage, ascending: [watts, seconds].
    power_seconds: list[tuple[float, float]] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class _Integral:
    """Cumulative work at nondecreasing query times, without repeated searches."""

    def __init__(self, points):
        self.points, self.index = points, 0

    def __call__(self, t: float) -> float:
        points, i = self.points, self.index
        while i < len(points) - 2 and points[i + 1][0] <= t:
            i += 1
        self.index = i
        (t0, w0), (t1, w1) = points[i], points[i + 1]
        return w0 + (t - t0) / (t1 - t0) * (w1 - w0)


def _best_window(points, duration: float) -> tuple[float, float] | None:
    """Maximum mean power and its earliest start in one block.

    Work over a fixed window is piecewise linear in its start, so an optimum
    starts or ends exactly on a sample.
    """
    first, last = points[0][0], points[-1][0]
    if last - first < duration:
        return None
    best = None
    for starts in (
        (t for t, _ in points if t + duration <= last),
        (t - duration for t, _ in points if t - duration >= first),
    ):
        low, high = _Integral(points), _Integral(points)
        for start in starts:
            value = (high(start + duration) - low(start)) / duration
            if best is None or value > best[0] or value == best[0] and start < best[1]:
                best = value, start
    return best


def power_curve(activity: Activity, blocks) -> list[CurvePoint]:
    result = []
    for duration in CURVE_DURATIONS:
        best = None
        for points in blocks:
            found = _best_window(points, duration)
            if found and (best is None or found[0] > best[0]):
                best = found
        if best:
            result.append(
                CurvePoint(
                    duration_s=duration,
                    # Epoch-second floats carry ~1e-5 W of noise; rounding also
                    # makes equal efforts tie, so the earliest one is kept.
                    power_w=round(max(0.0, best[0]), 3),
                    start=datetime.fromtimestamp(best[1], activity.start.tzinfo),
                )
            )
    return result


def weighted_power(blocks) -> tuple[float | None, float]:
    """Fourth-power mean of the trailing 30 s average, sampled every second.

    Only windows wholly inside a block count, so neither invented zeros nor
    power from before a pause enters an average.
    """
    total, count = 0.0, 0
    for points in blocks:
        low, high = _Integral(points), _Integral(points)
        first, last = points[0][0], points[-1][0]
        for step in range(int(last - first - ROLLING_S) + 1 if last - first >= ROLLING_S else 0):
            start = first + step
            mean = max(0.0, (high(start + ROLLING_S) - low(start)) / ROLLING_S)
            total += mean**4
            count += 1
    return ((total / count) ** 0.25 if count else None), float(count)


def measure_power(activity: Activity) -> PowerMeasurement:
    result = PowerMeasurement()
    if not any(p.power_w is not None for p in activity.samples):
        result.warnings.append("no_power_data")
        return result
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
    if activity.timer_intervals:
        denominator = active_seconds(activity, activity.start, activity.end)
        result.timing_basis = "timer_events_union"
    else:
        timer = activity.source_summary.get("timer_s")
        if isinstance(timer, (int, float)) and 0 <= timer < elapsed - 1:
            result.warnings.append("unlocated_timer_pauses")
    result.denominator_seconds = denominator
    exposure = defaultdict(float)
    for a, b in zip(activity.samples, activity.samples[1:], strict=False):
        if valid_dt(a, b) is None or a.power_w is None:
            continue
        seconds = active_seconds(activity, a.time, b.time)
        if seconds > 0:
            exposure[a.power_w] += seconds
    valid = sum(exposure.values())
    if denominator <= 0 or valid <= 0:
        result.warnings.append("no_valid_power_exposure")
        return result
    result.power_seconds = sorted(exposure.items())
    result.valid_power_seconds = valid
    result.zero_power_seconds = exposure.get(0.0, 0.0)
    result.coverage = min(1.0, valid / denominator)
    result.work_j = sum(watts * seconds for watts, seconds in exposure.items())
    result.average_power_w = result.work_j / valid
    result.maximum_power_w = max(exposure)
    if result.maximum_power_w > IMPLAUSIBLE_POWER_W:
        result.warnings.append("implausible_power")
    if result.coverage < 1 - 1e-9:
        result.warnings.append("partial_power_coverage")
    blocks = power_blocks(activity)
    result.curve = power_curve(activity, blocks)
    result.weighted_power_w, result.weighted_seconds = weighted_power(blocks)
    if result.weighted_power_w is not None and valid < SHORT_WEIGHTED_S:
        result.warnings.append("short_weighted_power")
    return result


def power_zones(measurement: PowerMeasurement, ftp_w: float, plan: PowerPlan) -> list[dict]:
    """Seconds per zone. A wattage exactly on a bound belongs to the higher zone."""
    # Rounding keeps 0.55 * 200 at 110 W instead of a float just above it.
    bounds = [round(fraction * ftp_w, 6) for fraction in plan.zone_lower_bounds]
    seconds = [0.0] * len(bounds)
    for watts, exposure in measurement.power_seconds:
        seconds[bisect_right(bounds, watts) - 1] += exposure
    return [
        {
            "zone": index + 1,
            "lower_w": lower,
            "upper_w": bounds[index + 1] if index + 1 < len(bounds) else None,
            "seconds": seconds[index],
        }
        for index, lower in enumerate(bounds)
    ]


def apply_ftp(measurement: PowerMeasurement, sport: str, day: date | None, plan: PowerPlan) -> dict:
    """Intensity, load and zones under the FTP effective on the activity's day."""
    profile = plan.profile_for(sport, day)
    weighted = measurement.weighted_power_w
    warnings = []
    intensity = load = None
    zones = []
    if measurement.power_seconds:
        if profile is None:
            warnings.append(
                "missing_ftp_profile" if sport in SPORT_GROUPS else "no_power_zones_for_sport"
            )
        else:
            zones = power_zones(measurement, profile.ftp_w, plan)
            if weighted is not None:
                intensity = weighted / profile.ftp_w
            if measurement.coverage < plan.minimum_power_coverage:
                warnings.append("insufficient_power_coverage")
            elif intensity is not None and "unlocated_timer_pauses" not in measurement.warnings:
                # Partial coverage is never scaled up to guess missing exposure.
                load = measurement.valid_power_seconds / 3600 * intensity**2 * 100
    average = measurement.average_power_w
    return {
        "group": SPORT_GROUPS.get(sport),
        "ftp_w": profile.ftp_w if profile else None,
        "ftp_effective_from": profile.effective_from.isoformat() if profile else None,
        "variability_index": weighted / average if weighted is not None and average else None,
        "intensity": intensity,
        "load": load,
        "zones": zones,
        "warnings": warnings,
    }
