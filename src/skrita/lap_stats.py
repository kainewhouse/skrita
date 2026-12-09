"""On-demand device-lap statistics, independent calculation version 1.0.0.

``lap_stats(Activity)`` returns JSON-ready ``version``, ``analysis_version``,
``warnings`` and ``laps``. Each lap has a one-based ``ordinal``, its unmodified
canonical ``source`` (bounds and device totals), ``metrics`` using the existing
Metric wire shape, and ``warnings``. Source totals are never substituted for
derived distance or inferred timestamps. Missing/reversed/zero-width bounds
retain the source lap but produce null metrics.

Motion/grade preparation runs once over the full activity, using the same
accepted distance edges, timer union, centred speed decisions and smoothed
altitude/Minetti grades as activity_stats. Lap windows fractionally clip those
prepared decisions; they do not rerun smoothing or short-stop detection. Shared
boundaries have zero duration. Positive source-window overlaps are reported,
not silently reassigned; overlapping laps must not be summed.

Distance includes timer-active measured odometer bridges, labelled separately;
bridges never carry sensors or GAP. Sensor exposure follows analysis.valid_dt
and left-held samples independently of GPS/distance availability. Zero HR is
missing; measured zero cadence/power is valid. Coverage uses exact timer-event
seconds when available, otherwise the explicit lap wall-clock span. Device
timer totals without pause locations cannot place pauses: flag this ambiguity
and retain observed averages without extrapolation. Moving pace divides
observed moving seconds by accepted *timer-active* lap distance; unlike the
whole-activity headline, paused travel is excluded from this distance.
"""

from bisect import bisect_right
from dataclasses import dataclass

from skrita.activity_stats import FOOT_SPORTS, Timer, _grades, _motion, _pieces, elevation
from skrita.analysis import ANALYSIS_VERSION, distance_intervals, valid_dt
from skrita.models import Activity, Metric

LAP_STATS_VERSION = "1.0.0"
_SENSORS = (("heart_rate_bpm", "bpm"), ("cadence_rpm", "rpm"), ("power_w", "W"))
_METRICS = (
    ("elapsed_s", "s"),
    ("active_time_s", "s"),
    ("distance_m", "m"),
    ("moving_time_s", "s"),
    ("average_moving_pace_s_per_km", "s/km"),
    ("average_gap_pace_s_per_km", "s/km"),
    *(("average_" + field, unit) for field, unit in _SENSORS),
)


@dataclass(frozen=True)
class _Motion:
    start: float
    end: float
    distance: float
    moving: bool
    ratio: float | None = None
    bridge: bool = False


@dataclass(frozen=True)
class _Sensor:
    start: float
    end: float
    values: tuple[float | None, ...]


def _overlaps(pieces, ends, start, end):
    """Only visit intersecting prepared intervals; equality has no exposure."""
    for index in range(bisect_right(ends, start), len(pieces)):
        piece = pieces[index]
        if piece.start >= end:
            break
        left, right = max(start, piece.start), min(end, piece.end)
        if right > left:
            yield piece, right - left


def _prepare(activity, timer):
    warnings = list(activity.warnings)
    times = [p.time for p in activity.samples if p.time is not None]
    invalid = (
        bool(activity.start and activity.end and activity.end < activity.start)
        or any(b <= a for a, b in zip(times, times[1:], strict=False))
        or any(
            (activity.start and t < activity.start) or (activity.end and t > activity.end)
            for t in times
        )
    )
    if invalid:
        warnings.append("invalid_time_activity_stats")
    if any(i.end <= i.start for i in activity.timer_intervals):
        warnings.append("invalid_timer_intervals")
    invalid = invalid or timer.explicit and not timer.ranges
    edges, method, distance_warnings = distance_intervals(activity)
    warnings.extend(distance_warnings)
    if invalid:
        return [], [], bool(edges), warnings, True
    smooth, *_ = elevation(activity, timer)
    groups, _, _, _, threshold = _pieces(activity, edges, timer, smooth)
    _motion(groups, method, threshold)
    if activity.sport in FOOT_SPORTS:
        _grades(groups, warnings)
    motion = [
        _Motion(p.start, p.end, p.distance, p.moving, p.ratio) for group in groups for p in group
    ]
    for index, seconds, distance, bridge in edges:
        if bridge:
            start = activity.samples[index].time.timestamp()
            end = activity.samples[index + 1].time.timestamp()
            for left, right in timer.clips(start, end):
                motion.append(
                    _Motion(
                        left,
                        right,
                        distance * (right - left) / seconds,
                        distance / seconds >= threshold,
                        bridge=True,
                    )
                )
    motion.sort(key=lambda p: p.start)
    sensors = []
    for a, b in zip(activity.samples, activity.samples[1:], strict=False):
        if valid_dt(a, b) is None:
            continue
        values = tuple(getattr(a, field) for field, _ in _SENSORS)
        values = (values[0] or None, *values[1:])
        for left, right in timer.clips(a.time.timestamp(), b.time.timestamp()):
            sensors.append(_Sensor(left, right, values))
    return motion, sensors, bool(edges), warnings, False


def _metric(value, unit, method, coverage=None, **details):
    return Metric(
        value=value, unit=unit, method=method, coverage=coverage, details=details
    ).model_dump(mode="json")


def _coverage(seconds, denominator):
    return min(1.0, seconds / denominator) if denominator else None


def _overlapping_laps(laps):
    windows = sorted(
        (lap.start, lap.end, i)
        for i, lap in enumerate(laps)
        if lap.start and lap.end and lap.end > lap.start
    )
    overlaps = set()
    latest_end = latest_index = None
    for start, end, index in windows:
        if latest_end is not None and start < latest_end:
            overlaps.update((index, latest_index))
        if latest_end is None or end > latest_end:
            latest_end, latest_index = end, index
    return overlaps


def lap_stats(activity: Activity) -> dict:
    """Derive all source laps once, without mutating canonical data or storage."""
    result = {
        "version": LAP_STATS_VERSION,
        "analysis_version": ANALYSIS_VERSION,
        "warnings": [],
        "laps": [],
    }
    if not activity.laps:
        return result
    timer = Timer(activity)
    motion, sensors, has_motion, warnings, invalid = _prepare(activity, timer)
    motion_ends, sensor_ends = [p.end for p in motion], [p.end for p in sensors]
    overlaps = _overlapping_laps(activity.laps)
    if overlaps:
        warnings.append("overlapping_lap_windows")
    result["warnings"] = sorted(set(warnings))
    for index, lap in enumerate(activity.laps):
        row = {
            "ordinal": index + 1,
            "source": lap.model_dump(mode="json"),
            "metrics": {
                name: _metric(None, unit, "unavailable_lap_window") for name, unit in _METRICS
            },
            "warnings": list(result["warnings"]),
        }
        result["laps"].append(row)
        if lap.start is None or lap.end is None:
            row["warnings"].append("missing_lap_bounds")
            continue
        if lap.end <= lap.start:
            row["warnings"].append("invalid_lap_bounds")
            continue
        _lap_metrics(
            activity,
            lap,
            row,
            timer,
            motion,
            motion_ends,
            sensors,
            sensor_ends,
            has_motion,
            invalid,
        )
        row["warnings"] = sorted(set(row["warnings"]))
    return result


def _lap_metrics(
    activity, lap, row, timer, motion, motion_ends, sensors, sensor_ends, has_motion, invalid
):
    metrics, warnings = row["metrics"], row["warnings"]
    start, end = lap.start.timestamp(), lap.end.timestamp()
    elapsed = end - start
    metrics["elapsed_s"] = _metric(elapsed, "s", "lap_wall_clock_bounds")
    if (activity.start and lap.start < activity.start) or (activity.end and lap.end > activity.end):
        warnings.append("lap_outside_activity_bounds")
    active = timer.seconds(start, end) if timer.explicit and timer.ranges else None
    active_method = "timer_events_union" if active is not None else "unknown_timer_locations"
    if active is None and lap.timer_s is not None:
        if lap.timer_s <= elapsed + 1:
            active = lap.timer_s
            active_method = "device_lap_timer_total"
        else:
            warnings.append("invalid_lap_timer_total")
    metrics["active_time_s"] = _metric(active, "s", active_method)
    denominator = timer.seconds(start, end) if timer.explicit and timer.ranges else elapsed
    basis = "timer_events_union" if timer.explicit and timer.ranges else "lap_wall_clock_bounds"
    source_timer = activity.source_summary.get("timer_s")
    full_elapsed = (
        (activity.end - activity.start).total_seconds() if activity.start and activity.end else None
    )
    unlocated = not timer.explicit and (
        active is not None
        and active < elapsed - 1
        or source_timer is not None
        and full_elapsed is not None
        and 0 <= source_timer < full_elapsed - 1
    )
    if unlocated:
        warnings.append("unlocated_timer_pauses")
    if invalid:
        return
    observed = distance = moving = flat = gap_seconds = bridge_seconds = bridge_distance = 0.0
    for piece, seconds in _overlaps(motion, motion_ends, start, end):
        share = seconds / (piece.end - piece.start)
        metres = piece.distance * share
        observed += seconds
        distance += metres
        if piece.bridge:
            bridge_seconds += seconds
            bridge_distance += metres
        if piece.moving:
            moving += seconds
            if piece.ratio is not None:
                flat += metres * piece.ratio
                gap_seconds += seconds
    coverage = _coverage(observed, denominator)
    known_inactive = timer.explicit and bool(timer.ranges) and denominator == 0
    metrics["distance_m"] = _metric(
        distance if observed or known_inactive else None,
        "m",
        "accepted_distance_edges_timer_clipped",
        coverage,
        valid_seconds=observed,
        coverage_basis=basis,
        bridged_distance_m=bridge_distance,
    )
    moving_value = moving if observed or known_inactive else None
    moving_method = "full_activity_centred_10s_speed_5s_stop_timer_clipped"
    if not has_motion:
        moving_value = active
        moving_method = "timer_fallback_no_motion_data"
        coverage = None
    metrics["moving_time_s"] = _metric(
        moving_value, "s", moving_method, coverage, valid_seconds=observed, coverage_basis=basis
    )
    metrics["average_moving_pace_s_per_km"] = _metric(
        1000 * moving_value / distance if distance and moving_value else None,
        "s/km",
        "moving_over_timer_active_distance",
        coverage,
    )
    metrics["average_gap_pace_s_per_km"] = _metric(
        1000 * gap_seconds / flat if flat else None,
        "s/km",
        "full_activity_minetti_2002_running_cost",
        _coverage(gap_seconds, moving_value) if activity.sport in FOOT_SPORTS else None,
        equivalent_flat_distance_m=flat,
        valid_moving_s=gap_seconds,
        walking_approximation=activity.sport in {"walking", "hiking"},
    )
    if coverage is not None and coverage < 0.99:
        warnings.append("partial_moving_coverage")
    if bridge_seconds:
        warnings.append("lap_bridged_recorded_distance")
    if activity.sport in FOOT_SPORTS and moving_value and gap_seconds < moving_value * 0.99:
        warnings.append("partial_gap_coverage")
    weighted, exposures = [0.0] * len(_SENSORS), [0.0] * len(_SENSORS)
    for piece, seconds in _overlaps(sensors, sensor_ends, start, end):
        for i, value in enumerate(piece.values):
            if value is not None:
                weighted[i] += value * seconds
                exposures[i] += seconds
    for i, (field, unit) in enumerate(_SENSORS):
        exposure = exposures[i]
        metrics["average_" + field] = _metric(
            weighted[i] / exposure if exposure else None,
            unit,
            "left_hold_valid_timer_intervals",
            _coverage(exposure, denominator),
            valid_seconds=exposure,
            coverage_basis=basis,
            pause_locations_known=timer.explicit,
        )
        if denominator and exposure < denominator * 0.99:
            warnings.append("partial_" + field + "_coverage")
