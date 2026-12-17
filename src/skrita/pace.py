"""Independent pace methods: grade-adjusted zones, efforts and race predictions.

Pure calculations; no database, UI, or provider calls. ``measure_pace`` depends
only on the recording. Zones and predictions are derived when they are read.
See docs/ALGORITHMS.md § Pace zones and race predictions.
"""

from bisect import bisect_right
from collections import defaultdict
from collections.abc import Iterable
from datetime import date, datetime

from pydantic import Field, model_validator

from skrita.activity_stats import Timer, _grades, _motion, _pieces, elevation, minetti_ratio
from skrita.analysis import distance_efforts, distance_intervals
from skrita.models import Activity, Model

PACE_VERSION = "1.0.0"
PACE_SPORTS = ("running", "indoor_running")
RIEGEL_EXPONENT = 1.06
THRESHOLD_S = 3600
WINDOW_DAYS = 90
# Riegel fitted races of about 3.5 to 230 minutes; nothing outside is used.
SOURCE_SECONDS = (210, 13800)
MAX_EXTRAPOLATION = 4.5
# Uphill running cost stops describing pace once climbing becomes hiking. Beyond this
# cost ratio (about an 8% grade) efforts get no further credit and time is unzoned.
STEEP_RATIO = 1.5
PREDICTION_TARGETS = (5000.0, 10000.0, 21097.5, 42195.0)
# World-record times rounded down. Anything faster is a recording error.
FASTEST_POSSIBLE_S = {
    400.0: 43,
    1000.0: 131,
    1609.344: 223,
    5000.0: 755,
    10000.0: 1571,
    21097.5: 3400,
    42195.0: 7200,
}


class ThresholdPace(Model):
    effective_from: date
    # 2:00 to 20:00 per km.
    threshold_s_per_km: float = Field(ge=120, le=1200)


class PacePlan(Model):
    thresholds: list[ThresholdPace] = Field(default_factory=list, max_length=512)
    # Lower bounds as fractions of threshold speed. Zone 1 starts at zero.
    zone_lower_bounds: tuple[float, float, float, float, float, float] = (
        *(0.0, 0.78, 0.88, 0.95, 1.01, 1.11),
    )
    # Without an entered threshold, use the one-hour pace estimated from recent runs.
    use_estimate: bool = True

    @model_validator(mode="after")
    def valid_configuration(self):
        bounds = self.zone_lower_bounds
        if bounds[0] != 0 or any(b <= a for a, b in zip(bounds, bounds[1:], strict=False)):
            raise ValueError("Six zone lower bounds must start at 0 and strictly increase")
        if bounds[-1] > 5:
            raise ValueError("Zone lower bounds are fractions of threshold speed, at most 5")
        days = [t.effective_from for t in self.thresholds]
        if len(days) != len(set(days)):
            raise ValueError("Only one threshold pace may start on a given date")
        self.thresholds = sorted(self.thresholds, key=lambda t: t.effective_from)
        return self

    def threshold_for(self, day: date | None) -> ThresholdPace | None:
        if day is None:
            return None
        return next((t for t in reversed(self.thresholds) if t.effective_from <= day), None)


class PaceSettingsInput(Model):
    expected_revision: int = Field(ge=0)
    plan: PacePlan


class PaceEffort(Model):
    distance_m: float
    seconds: float
    start: datetime


class PaceMeasurement(Model):
    """Threshold-independent results of one run."""

    version: str = PACE_VERSION
    # "grade_adjusted", or "pace" when the run has no altitude.
    basis: str = "grade_adjusted"
    moving_s: float = 0
    valid_s: float = 0
    coverage: float | None = None
    # Moving seconds on grades above STEEP_RATIO, kept out of speed_seconds.
    steep_s: float = 0
    # Moving seconds per flat-equivalent speed, ascending: [m/s, seconds].
    speed_seconds: list[tuple[float, float]] = Field(default_factory=list)
    # Fastest flat-equivalent efforts. Stops count; timer pauses end a window.
    efforts: list[PaceEffort] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


def minetti_limit_grade() -> float:
    """Grade at which the running cost reaches STEEP_RATIO."""
    return next(g / 1000 for g in range(450) if minetti_ratio(g / 1000) >= STEEP_RATIO)


def measure_pace(activity: Activity) -> PaceMeasurement:
    result = PaceMeasurement()
    if activity.sport not in PACE_SPORTS:
        result.warnings.append("no_pace_zones_for_sport")
        return result
    times = [p.time for p in activity.samples if p.time is not None]
    if (
        not activity.start
        or not activity.end
        or any(b <= a for a, b in zip(times, times[1:], strict=False))
        or any(t < activity.start or t > activity.end for t in times)
    ):
        result.warnings.append("invalid_time")
        return result
    timer = Timer(activity)
    edges, method, _ = distance_intervals(activity)
    if not edges:
        result.warnings.append("no_distance_data")
        return result
    smooth = elevation(activity, timer)[0]
    groups, _, _, bridged, threshold = _pieces(activity, edges, timer, smooth)
    _motion(groups, method, threshold)
    flat_only = activity.sport == "indoor_running" or all(z is None for z in smooth)
    if flat_only:
        result.basis = "pace"
        if activity.sport != "indoor_running":
            result.warnings.append("no_elevation_data")
    else:
        _grades(groups, [])
    exposure: dict[float, float] = defaultdict(float)
    blocks: list[list[tuple[float, float]]] = []
    result.moving_s = bridged
    for group in groups:
        block: list[tuple[float, float]] = []
        for piece in group:
            ratio = 1.0 if flat_only else piece.ratio
            if piece.moving:
                result.moving_s += piece.seconds
                if ratio is not None and ratio > STEEP_RATIO:
                    result.steep_s += piece.seconds
                elif ratio is not None:
                    exposure[round(piece.speed * ratio, 2)] += piece.seconds
            # No grade is measured while standing still; that time still counts.
            if ratio is None and piece.moving:
                if len(block) > 1:
                    blocks.append(block)
                block = []
                continue
            if not block:
                block.append((piece.start, 0.0))
            credit = min(ratio or 1.0, STEEP_RATIO)
            block.append((piece.end, block[-1][1] + piece.distance * credit))
        if len(block) > 1:
            blocks.append(block)
    result.speed_seconds = sorted(exposure.items())
    result.valid_s = sum(exposure.values()) + result.steep_s
    if result.moving_s:
        result.coverage = min(1.0, result.valid_s / result.moving_s)
        if result.coverage < 0.99:
            result.warnings.append("partial_pace_coverage")
    result.efforts = [
        PaceEffort(distance_m=e.target, seconds=e.value, start=e.start)
        for e in distance_efforts(activity, blocks, result.basis)
    ]
    if any(e.seconds < FASTEST_POSSIBLE_S.get(e.distance_m, 0) for e in result.efforts):
        result.warnings.append("implausible_pace")
    return result


def riegel_time(seconds: float, distance_m: float, target_m: float) -> float:
    return seconds * (target_m / distance_m) ** RIEGEL_EXPONENT


def one_hour_speed(seconds: float, distance_m: float) -> float:
    """Speed that the same fitness would hold for one hour."""
    return distance_m * (THRESHOLD_S / seconds) ** (1 / RIEGEL_EXPONENT) / THRESHOLD_S


def _usable(seconds: float, ratio: float) -> bool:
    low, high = SOURCE_SECONDS
    return low <= seconds <= high and 1 / MAX_EXTRAPOLATION <= ratio <= MAX_EXTRAPOLATION


def estimate_threshold(efforts: Iterable[dict]) -> dict | None:
    """Fastest one-hour speed that any recent effort supports."""
    best = None
    for effort in efforts:
        if not _usable(effort["seconds"], THRESHOLD_S / effort["seconds"]):
            continue
        speed = one_hour_speed(effort["seconds"], effort["distance_m"])
        if best is None or speed > best[0]:
            best = speed, effort
    return {"threshold_s_per_km": 1000 / best[0], "source": best[1]} if best else None


def predict(efforts: list[dict]) -> list[dict]:
    """Fastest time per race distance that any recent effort supports."""
    results = []
    for target in PREDICTION_TARGETS:
        best = None
        for effort in efforts:
            if not _usable(effort["seconds"], target / effort["distance_m"]):
                continue
            seconds = riegel_time(effort["seconds"], effort["distance_m"], target)
            if best is None or seconds < best[0]:
                best = seconds, effort
        results.append(
            {
                "distance_m": target,
                "seconds": best[0] if best else None,
                "pace_s_per_km": best[0] / target * 1000 if best else None,
                "source": best[1] if best else None,
            }
        )
    return results


def pace_zones(
    measurement: PaceMeasurement, threshold_s_per_km: float, plan: PacePlan
) -> list[dict]:
    """Seconds per zone. A speed exactly on a bound belongs to the faster zone."""
    threshold = 1000 / threshold_s_per_km
    bounds = [round(fraction * threshold, 6) for fraction in plan.zone_lower_bounds]
    seconds = [0.0] * len(bounds)
    for speed, exposure in measurement.speed_seconds:
        seconds[bisect_right(bounds, speed) - 1] += exposure
    return [
        {
            "zone": index + 1,
            "slowest_s_per_km": 1000 / lower if lower else None,
            "fastest_s_per_km": 1000 / bounds[index + 1] if index + 1 < len(bounds) else None,
            "seconds": seconds[index],
        }
        for index, lower in enumerate(bounds)
    ]
