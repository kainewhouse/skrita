"""Deterministic, versioned calculations. See docs/ALGORITHMS.md for semantics."""

from bisect import bisect_right
from datetime import datetime, timedelta

from skrita.geo import haversine
from skrita.models import Activity, Analysis, BestEffort, Metric, Sample

ANALYSIS_VERSION = "1.3.0"
MAX_GAP_S = 30
DISTANCE_TARGETS = (400.0, 1000.0, 1609.344, 5000.0, 10000.0, 21097.5, 42195.0)
POWER_TARGETS = (5.0, 30.0, 60.0, 300.0, 1200.0)


def speed_ceiling(sport: str) -> float:
    # Broad anomaly ceilings, not performance predictions. Unknown sports are
    # retained but cannot award distance records until classified by the user.
    if sport in {"running", "indoor_running"}:
        return 15.0
    if sport in {"walking", "hiking"}:
        return 12.0
    if "cycling" in sport:
        return 45.0
    return 100.0


def location(p: Sample):
    return (p.latitude, p.longitude) if p.latitude is not None and p.longitude is not None else None


def valid_dt(a: Sample, b: Sample) -> float | None:
    if a.time is None or b.time is None or a.part != b.part:
        return None
    dt = (b.time - a.time).total_seconds()
    return dt if 0 < dt <= MAX_GAP_S else None


def active_seconds(activity: Activity, start: datetime, end: datetime) -> float:
    if not activity.timer_intervals:
        return (end - start).total_seconds()
    # Merge first, so overlapping vendor events cannot double-count exposure.
    ranges = sorted((max(start, i.start), min(end, i.end)) for i in activity.timer_intervals)
    total, cursor = 0.0, start
    for a, b in ranges:
        a = max(a, cursor)
        if b > a:
            total += (b - a).total_seconds()
            cursor = b
    return total


def distance_intervals(activity: Activity):
    """Shared accepted odometer/GPS edges: (sample index, seconds, metres, gap)."""
    samples = activity.samples
    recorded = [p.distance_m for p in samples if p.distance_m is not None]
    use_recorded = len(recorded) >= 2 and all(
        b >= a for a, b in zip(recorded, recorded[1:], strict=False)
    )
    warnings = []
    if len(recorded) >= 2 and not use_recorded:
        warnings.append("distance_stream_reset_using_gps")
    edges = []
    ceiling = speed_ceiling(activity.sport)
    for i, (a, b) in enumerate(zip(samples, samples[1:], strict=False)):
        if a.time is None or b.time is None or a.part != b.part:
            continue
        dt = (b.time - a.time).total_seconds()
        if dt <= 0:
            continue
        delta = None
        if use_recorded and a.distance_m is not None and b.distance_m is not None:
            delta = b.distance_m - a.distance_m
        elif not use_recorded and location(a) and location(b):
            delta = haversine(location(a), location(b))
        if delta is None or (dt > MAX_GAP_S and not use_recorded):
            continue
        if delta / dt > ceiling:
            warnings.append("implausible_distance_jump")
            continue
        edges.append((i, dt, delta, dt > MAX_GAP_S))
    return edges, "recorded_distance" if use_recorded else "gps_haversine", sorted(set(warnings))


def distance_blocks(activity: Activity):
    """Continuous distance/time blocks, plus measured odometer distance over gaps."""
    edges, method, warnings = distance_intervals(activity)
    blocks, block, bridged = [], [], []
    previous = -2
    for i, dt, delta, gap in edges:
        if gap or i != previous + 1:
            if block:
                blocks.append(block)
                block = []
        if gap:
            bridged.append((dt, delta))
        else:
            if not block:
                block = [(activity.samples[i].time.timestamp(), 0.0)]
            block.append((activity.samples[i + 1].time.timestamp(), block[-1][1] + delta))
        previous = i if not gap else -2
    if block:
        blocks.append(block)
    return blocks, method, warnings, bridged


def _time_at_distance(
    block: list[tuple[float, float]], distances: list[float], distance: float, last: bool
) -> float:
    # On a plateau, starts use departure and finishes use arrival; stops inside
    # the interval still count. These candidates find windows between sample knots.
    distance = min(distances[-1], max(distances[0], distance))
    index = bisect_right(distances, distance) - 1
    if distances[index] == distance:
        if not last:
            while index > 0 and distances[index - 1] == distance:
                index -= 1
        return block[index][0]
    nxt = index + 1
    fraction = (distance - distances[index]) / (distances[nxt] - distances[index])
    return block[index][0] + fraction * (block[nxt][0] - block[index][0])


def distance_efforts(
    activity: Activity, blocks: list[list[tuple[float, float]]], method: str
) -> list[BestEffort]:
    results = []
    for target in DISTANCE_TARGETS:
        best = None
        for block in blocks:
            distances = [p[1] for p in block]
            total = distances[-1]
            if total < target:
                continue
            candidates = {d for d in distances if d + target <= total}
            candidates.update(d - target for d in distances if d >= target)
            for start_d in sorted(candidates):
                start = _time_at_distance(block, distances, start_d, last=True)
                end = _time_at_distance(block, distances, start_d + target, last=False)
                if end > start and (best is None or end - start < best[0]):
                    best = (end - start, start, end)
        if best:
            results.append(
                BestEffort(
                    kind="distance",
                    target=target,
                    value=best[0],
                    start=datetime.fromtimestamp(best[1], activity.start.tzinfo),
                    end=datetime.fromtimestamp(best[2], activity.start.tzinfo),
                    method=method,
                )
            )
    return results


def power_blocks(activity: Activity) -> list[list[tuple[float, float]]]:
    """Uninterrupted (timestamp, cumulative joules) knots from left-hold power.

    Missing power, a recording gap, a track break or any timer pause ends a
    block; a measured zero does not.
    """
    blocks, block = [], []
    for a, b in zip(activity.samples, activity.samples[1:], strict=False):
        dt = valid_dt(a, b)
        valid = dt and a.power_w is not None and active_seconds(activity, a.time, b.time) == dt
        if not valid:
            if block:
                blocks.append(block)
                block = []
            continue
        if not block:
            block.append((a.time.timestamp(), 0.0))
        block.append((b.time.timestamp(), block[-1][1] + a.power_w * dt))
    if block:
        blocks.append(block)
    return blocks


def power_efforts(activity: Activity) -> list[BestEffort]:
    blocks = power_blocks(activity)
    results = []
    for duration in POWER_TARGETS:
        best = None
        for points in blocks:
            times = [p[0] for p in points]

            def integral(t: float, points=points, times=times) -> float:
                i = min(len(points) - 2, bisect_right(times, t) - 1)
                fraction = (t - times[i]) / (times[i + 1] - times[i])
                return points[i][1] + fraction * (points[i + 1][1] - points[i][1])

            candidates = {t for t in times if t + duration <= times[-1]}
            candidates.update(t - duration for t in times if t - duration >= times[0])
            for start in sorted(candidates):
                value = (integral(start + duration) - integral(start)) / duration
                if best is None or value > best[0]:
                    best = value, start
        if best:
            start = datetime.fromtimestamp(best[1], activity.start.tzinfo)
            results.append(
                BestEffort(
                    kind="power",
                    target=duration,
                    value=best[0],
                    start=start,
                    end=start + timedelta(seconds=duration),
                    method="left_hold_power_integral",
                )
            )
    return results


def analyze(activity: Activity) -> Analysis:
    metrics: dict[str, Metric] = {}
    warnings = list(activity.warnings)

    def metric(name, value, unit, method, coverage=None, **details):
        metrics[name] = Metric(
            value=value, unit=unit, method=method, coverage=coverage, details=details
        )

    elapsed = (
        (activity.end - activity.start).total_seconds() if activity.start and activity.end else None
    )
    if elapsed is not None and elapsed < 0:
        warnings.append("invalid_activity_bounds")
        elapsed = None
    metric("elapsed_s", elapsed, "s", "wall_clock_bounds")
    timer = activity.source_summary.get("timer_s")
    timer_method = "device_summary"
    if activity.timer_intervals and activity.start and activity.end:
        timer = active_seconds(activity, activity.start, activity.end)
        timer_method = "timer_events_union"
    if timer is not None and (timer < 0 or elapsed is not None and timer > elapsed + 1):
        warnings.append("invalid_timer_total")
        timer = None
    metric("timer_s", timer, "s", timer_method)
    blocks, distance_method, distance_warnings, bridged = distance_blocks(activity)
    warnings.extend(distance_warnings)
    distance = (
        sum(b[-1][1] for b in blocks) + sum(m for _, m in bridged) if blocks or bridged else None
    )
    distance_seconds = sum(b[-1][0] - b[0][0] for b in blocks) + sum(t for t, _ in bridged)
    coverage = min(1, distance_seconds / elapsed) if elapsed else None
    if distance is None and activity.source_summary.get("distance_m") is not None:
        distance = activity.source_summary["distance_m"]
        distance_method = "device_summary"
    if coverage is not None and coverage < 0.99 and blocks:
        warnings.append("partial_distance_coverage")
    metric(
        "distance_m",
        distance,
        "m",
        distance_method,
        coverage,
        gap_bridged_m=sum(m for _, m in bridged),
    )
    time_basis = timer if timer is not None else elapsed
    metric(
        "average_speed_mps",
        distance / time_basis if distance is not None and time_basis else None,
        "m/s",
        "distance_over_timer" if timer is not None else "distance_over_elapsed",
        coverage,
    )
    for field, unit in (("heart_rate_bpm", "bpm"), ("power_w", "W"), ("cadence_rpm", "rpm")):
        weighted, seconds = 0.0, 0.0
        for a, b in zip(activity.samples, activity.samples[1:], strict=False):
            dt, value = valid_dt(a, b), getattr(a, field)
            if dt and value is not None and not (field == "heart_rate_bpm" and value == 0):
                active = active_seconds(activity, a.time, b.time)
                weighted += value * active
                seconds += active
        denominator = timer if timer is not None else elapsed
        metric(
            "average_" + field,
            weighted / seconds if seconds else None,
            unit,
            "left_hold_valid_timer_intervals",
            min(1, seconds / denominator) if denominator else None,
            valid_seconds=seconds,
        )
        if field == "power_w":
            metric(
                "work_j",
                weighted if seconds else None,
                "J",
                "measured_power_integral",
                min(1, seconds / denominator) if denominator else None,
            )
    # Preserve the source ascent/descent. A noise-sensitive GPS sum is deliberately
    # not presented as a trustworthy replacement for a device/barometer total.
    for key, unit in (
        ("distance_m", "m"),
        ("elapsed_s", "s"),
        ("timer_s", "s"),
        ("ascent_m", "m"),
        ("descent_m", "m"),
    ):
        metric("device_" + key, activity.source_summary.get(key), unit, "device_summary")
    efforts = []
    if activity.start and "non_monotonic_timestamps" not in warnings:
        efforts = distance_efforts(activity, blocks, distance_method) + power_efforts(activity)
    # Obvious bad distance data may be inspected but cannot award a personal best.
    if distance_warnings:
        for effort in efforts:
            if effort.kind == "distance":
                effort.eligible = False
    if activity.sport == "other" or activity.sport.isdigit():
        warnings.append("unclassified_sport_records_require_review")
        for effort in efforts:
            effort.eligible = False
    from skrita.activity_stats import activity_stats

    derived = activity_stats(activity, metrics)
    metrics.update(derived.metrics)
    warnings.extend(derived.warnings)
    return Analysis(
        version=ANALYSIS_VERSION,
        metrics=metrics,
        efforts=efforts,
        warnings=sorted(set(warnings)),
        splits=derived.splits,
    )
