"""Full-resolution activity statistics and bounded display streams (analysis 1.3.0).

Pure calculations only. See ALGORITHMS.md for thresholds and missing-data rules.
"""

from bisect import bisect_left, bisect_right
from dataclasses import dataclass, field
from statistics import median

from skrita.analysis import (
    ANALYSIS_VERSION,
    MAX_GAP_S,
    distance_intervals,
    location,
)
from skrita.geo import haversine
from skrita.models import Activity, DistanceSplit, Metric

FOOT_SPORTS = {"running", "trail_running", "walking", "hiking"}
ELEVATION_DEADBAND_M = 3.0
GRADE_WINDOW_M = 100.0
MIN_GRADE_SUPPORT_M = 10.0


class Timer:
    """Sorted union with binary-search clipping; no per-sample full event scans."""

    def __init__(self, activity):
        self.ranges = []
        for interval in sorted(activity.timer_intervals, key=lambda x: x.start):
            a, b = interval.start.timestamp(), interval.end.timestamp()
            if b <= a:
                continue
            if self.ranges and a <= self.ranges[-1][1]:
                self.ranges[-1] = (self.ranges[-1][0], max(b, self.ranges[-1][1]))
            else:
                self.ranges.append((a, b))
        self.ends = [b for _, b in self.ranges]
        self.explicit = bool(activity.timer_intervals)

    def clips(self, start, end):
        if not self.explicit:
            return [(start, end)]
        result = []
        for i in range(bisect_right(self.ends, start), len(self.ranges)):
            a, b = self.ranges[i]
            if a >= end:
                break
            result.append((max(a, start), min(b, end)))
        return result

    def seconds(self, start, end):
        return sum(b - a for a, b in self.clips(start, end))


def interpolate(xs, ys, x):
    if x <= xs[0]:
        return ys[0]
    if x >= xs[-1]:
        return ys[-1]
    i = bisect_right(xs, x) - 1
    fraction = (x - xs[i]) / (xs[i + 1] - xs[i])
    return ys[i] + (ys[i + 1] - ys[i]) * fraction


def minetti_ratio(grade):
    i = max(-0.45, min(0.45, grade))
    return (155.4 * i**5 - 30.4 * i**4 - 43.3 * i**3 + 46.3 * i**2 + 19.5 * i + 3.6) / 3.6


def hysteresis(values, threshold=ELEVATION_DEADBAND_M):
    """Book excursions after threshold, follow extrema until a real reversal."""
    if not values:
        return 0.0, 0.0
    anchor = extreme = values[0]
    direction = 0
    gain = loss = 0.0
    for z in values[1:]:
        if direction == 0:
            if abs(z - anchor) >= threshold:
                direction = 1 if z > anchor else -1
                extreme = z
        elif direction > 0:
            if z > extreme:
                extreme = z
            elif extreme - z >= threshold:
                gain += extreme - anchor
                anchor, extreme, direction = extreme, z, -1
        else:
            if z < extreme:
                extreme = z
            elif z - extreme >= threshold:
                loss += anchor - extreme
                anchor, extreme, direction = extreme, z, 1
    if direction > 0:
        gain += extreme - anchor
    elif direction < 0:
        loss += anchor - extreme
    return gain, loss


def smooth_heights(raw):
    """Five-sample median then five-sample mean within one continuous block."""
    med = [median(raw[max(0, j - 2) : j + 3]) for j in range(len(raw))]
    prefix = [0.0]
    for z in med:
        prefix.append(prefix[-1] + z)
    for j in range(len(med)):
        lo, hi = max(0, j - 2), min(len(med), j + 3)
        yield (prefix[hi] - prefix[lo]) / (hi - lo)


def elevation(activity, timer):
    samples = activity.samples
    smooth = [None] * len(samples)
    groups, group = [], []
    for i, sample in enumerate(samples):
        connects = False
        if (
            group
            and group[-1] == i - 1
            and sample.altitude_m is not None
            and sample.time
            and samples[i - 1].time
            and sample.part == samples[i - 1].part
        ):
            a, b = samples[i - 1].time.timestamp(), sample.time.timestamp()
            connects = 0 < b - a <= MAX_GAP_S and timer.seconds(a, b) >= b - a - 1e-6
        if not connects and group:
            groups.append(group)
            group = []
        if sample.altitude_m is not None and sample.time is not None:
            group.append(i)
    if group:
        groups.append(group)
    for indices in groups:
        raw = [samples[i].altitude_m for i in indices]
        for i, height in zip(indices, smooth_heights(raw), strict=True):
            smooth[i] = height
    gain = loss = seconds = 0.0
    chunks, chunk = [], []
    previous_end = None
    bridged = False
    for i, (a, b) in enumerate(zip(samples, samples[1:], strict=False)):
        if (
            a.time is None
            or b.time is None
            or a.part != b.part
            or smooth[i] is None
            or smooth[i + 1] is None
        ):
            if chunk:
                chunks.append(chunk)
                chunk = []
            previous_end = None
            continue
        start, end = a.time.timestamp(), b.time.timestamp()
        dt = end - start
        clips = timer.clips(start, end) if dt > 0 else []
        if dt > MAX_GAP_S:
            if not timer.explicit or timer.seconds(start, end) < dt - 1e-6:
                clips = []
            elif clips:
                bridged = True
        for left, right in clips:
            za = smooth[i] + (smooth[i + 1] - smooth[i]) * (left - start) / dt
            zb = smooth[i] + (smooth[i + 1] - smooth[i]) * (right - start) / dt
            if previous_end != left:
                if chunk:
                    chunks.append(chunk)
                chunk = [za]
            chunk.append(zb)
            previous_end = right
            seconds += right - left
        if not clips:
            if chunk:
                chunks.append(chunk)
                chunk = []
            previous_end = None
    if chunk:
        chunks.append(chunk)
    for values in chunks:
        up, down = hysteresis(values)
        gain += up
        loss += down
    return smooth, gain if seconds else None, loss if seconds else None, seconds, bridged


@dataclass
class Piece:
    index: int
    block: int
    start: float
    end: float
    d0: float
    d1: float
    z0: float | None
    z1: float | None
    hr: float | None
    cadence: float | None
    lat0: float | None
    lon0: float | None
    lat1: float | None
    lon1: float | None
    speed: float = 0.0
    moving: bool = False
    ratio: float | None = None

    @property
    def seconds(self):
        return self.end - self.start

    @property
    def distance(self):
        return self.d1 - self.d0


@dataclass
class Stats:
    metrics: dict[str, Metric] = field(default_factory=dict)
    splits: dict[str, list[DistanceSplit]] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    points: list[dict] = field(default_factory=list)


def _pieces(activity, edges, timer, smooth):
    groups, group = [], []
    cumulative = [0.0] * len(activity.samples)
    total = bridged_active = bridged_moving = 0.0
    threshold = 0.3 if activity.sport in {"cross_country_skiing", "alpine_skiing"} else 0.5
    by_index = {edge[0]: edge for edge in edges}
    previous = None
    block = 0
    for i, (a, b) in enumerate(zip(activity.samples, activity.samples[1:], strict=False)):
        edge = by_index.get(i)
        if edge:
            _, dt, delta, gap = edge
            start, end = a.time.timestamp(), b.time.timestamp()
            clips = timer.clips(start, end)
            if gap:
                active = sum(y - x for x, y in clips)
                bridged_active += active
                if delta / dt >= threshold:
                    bridged_moving += active
            else:
                for left, right in clips:
                    if previous != left:
                        if group:
                            groups.append(group)
                            group = []
                        block += 1
                    f0, f1 = (left - start) / dt, (right - start) / dt

                    def lerp(v0, v1, fraction):
                        return (
                            v0 + (v1 - v0) * fraction if v0 is not None and v1 is not None else None
                        )

                    group.append(
                        Piece(
                            i,
                            block,
                            left,
                            right,
                            total + delta * f0,
                            total + delta * f1,
                            lerp(smooth[i], smooth[i + 1], f0),
                            lerp(smooth[i], smooth[i + 1], f1),
                            a.heart_rate_bpm if a.heart_rate_bpm else None,
                            a.cadence_rpm,
                            lerp(a.latitude, b.latitude, f0),
                            lerp(a.longitude, b.longitude, f0),
                            lerp(a.latitude, b.latitude, f1),
                            lerp(a.longitude, b.longitude, f1),
                        )
                    )
                    previous = right
            total += delta
            if gap or not clips:
                previous = None
        else:
            previous = None
        cumulative[i + 1] = total
    if group:
        groups.append(group)
    return groups, cumulative, bridged_active, bridged_moving, threshold


def _motion(groups, method, threshold):
    for group in groups:
        times = [p.start for p in group] + [group[-1].end]
        distances = [p.d0 for p in group] + [group[-1].d1]
        lat = [p.lat0 for p in group] + [group[-1].lat1]
        lon = [p.lon0 for p in group] + [group[-1].lon1]
        slow = []

        def flush(slow=slow):
            if sum(p.seconds for p in slow) < 5:
                for p in slow:
                    p.moving = True
            slow.clear()

        for piece in group:
            mid = (piece.start + piece.end) / 2
            left, right = max(times[0], mid - 5), min(times[-1], mid + 5)
            if method == "recorded_distance":
                delta = interpolate(times, distances, right) - interpolate(times, distances, left)
            else:
                delta = haversine(
                    (interpolate(times, lat, left), interpolate(times, lon, left)),
                    (interpolate(times, lat, right), interpolate(times, lon, right)),
                )
            piece.speed = delta / (right - left)
            piece.moving = piece.speed >= threshold
            if piece.moving:
                flush()
            else:
                slow.append(piece)
        flush()


def _grades(groups, warnings):
    for group in groups:
        chunks, chunk = [], []
        for p in group:
            if p.z0 is None or p.z1 is None:
                if chunk:
                    chunks.append(chunk)
                    chunk = []
            else:
                chunk.append(p)
        if chunk:
            chunks.append(chunk)
        for chunk in chunks:
            # Collapse stationary-distance knots, keeping latest altitude. No
            # slope is assigned without at least 10 m of horizontal support.
            xs, zs = [], []
            for d, z in [(p.d0, p.z0) for p in chunk] + [(chunk[-1].d1, chunk[-1].z1)]:
                if xs and d == xs[-1]:
                    zs[-1] = z
                else:
                    xs.append(d)
                    zs.append(z)
            for p in chunk:
                mid = (p.d0 + p.d1) / 2
                lo, hi = max(xs[0], mid - GRADE_WINDOW_M / 2), min(xs[-1], mid + GRADE_WINDOW_M / 2)
                if hi - lo < MIN_GRADE_SUPPORT_M:
                    continue
                grade = (interpolate(xs, zs, hi) - interpolate(xs, zs, lo)) / (hi - lo)
                if abs(grade) > 0.45:
                    warnings.append("gap_grade_clamped")
                p.ratio = minetti_ratio(grade)


def _splits(groups, length):
    result = []
    for group in groups:
        accum = None

        def new(start):
            return dict(
                start=start,
                end=start,
                distance=0.0,
                elapsed=0.0,
                moving=0.0,
                flat=0.0,
                gap_seconds=0.0,
                elevation=0.0,
                elevation_known=True,
                hr=0.0,
                hr_seconds=0.0,
                cadence=0.0,
                cadence_seconds=0.0,
            )

        def finish(a, group=group):
            if not a or a["distance"] <= 1e-7:
                return
            result.append(
                DistanceSplit(
                    ordinal=len(result) + 1,
                    block=group[0].block,
                    start_distance_m=a["start"],
                    end_distance_m=a["end"],
                    distance_m=a["distance"],
                    elapsed_s=a["elapsed"],
                    moving_time_s=a["moving"],
                    moving_pace_s_per_km=1000 * a["moving"] / a["distance"]
                    if a["moving"]
                    else None,
                    gap_pace_s_per_km=1000 * a["gap_seconds"] / a["flat"] if a["flat"] else None,
                    gap_coverage=a["gap_seconds"] / a["moving"] if a["moving"] else None,
                    elevation_change_m=a["elevation"] if a["elevation_known"] else None,
                    average_heart_rate_bpm=a["hr"] / a["hr_seconds"] if a["hr_seconds"] else None,
                    heart_rate_coverage=a["hr_seconds"] / a["elapsed"],
                    average_cadence_rpm=a["cadence"] / a["cadence_seconds"]
                    if a["cadence_seconds"]
                    else None,
                    cadence_coverage=a["cadence_seconds"] / a["elapsed"],
                    partial=a["distance"] < length - 1e-6,
                )
            )

        for p in group:
            fraction = 0.0
            while fraction < 1 - 1e-10:
                if accum is None:
                    accum = new(p.d0 + fraction * p.distance)
                share = (
                    min(1 - fraction, (length - accum["distance"]) / p.distance)
                    if p.distance
                    else 1.0
                )
                seconds = p.seconds * share
                distance = p.distance * share
                accum["elapsed"] += seconds
                accum["distance"] += distance
                accum["end"] = p.d0 + (fraction + share) * p.distance
                if p.moving:
                    accum["moving"] += seconds
                    if p.ratio is not None:
                        accum["gap_seconds"] += seconds
                        accum["flat"] += distance * p.ratio
                if p.z0 is None or p.z1 is None:
                    accum["elevation_known"] = False
                else:
                    accum["elevation"] += (p.z1 - p.z0) * share
                for name, value in (("hr", p.hr), ("cadence", p.cadence)):
                    if value is not None:
                        accum[name] += value * seconds
                        accum[name + "_seconds"] += seconds
                fraction += share
                if accum["distance"] >= length - 1e-7:
                    finish(accum)
                    accum = None
        finish(accum)
    return result


def activity_stats(
    activity: Activity, base_metrics: dict[str, Metric] | None = None, *, charts=False
):
    result = Stats()
    base = base_metrics or {}
    elapsed = base.get("elapsed_s")
    elapsed = (
        elapsed.value
        if elapsed
        else (
            (activity.end - activity.start).total_seconds()
            if activity.end and activity.start
            else None
        )
    )
    timer = Timer(activity)
    timer_value = base.get("timer_s")
    timer_value = timer_value.value if timer_value else activity.source_summary.get("timer_s")
    if timer.explicit and activity.start and activity.end:
        timer_value = timer.seconds(activity.start.timestamp(), activity.end.timestamp())
    if timer_value is not None and (
        timer_value < 0 or elapsed is not None and timer_value > elapsed + 1
    ):
        timer_value = None
    denominator = timer_value if timer_value is not None else elapsed
    times = [p.time for p in activity.samples if p.time is not None]
    invalid_time = any(b <= a for a, b in zip(times, times[1:], strict=False)) or any(
        (activity.start and t < activity.start) or (activity.end and t > activity.end)
        for t in times
    )
    if invalid_time:
        result.warnings.append("invalid_time_activity_stats")
    if not timer.explicit and timer_value is not None and elapsed and timer_value < elapsed - 1:
        result.warnings.append("moving_unlocated_timer_pauses")
    edges, method, _ = distance_intervals(activity)
    smooth, gain, loss, elevation_seconds, elevation_gap = elevation(activity, timer)
    groups, cumulative, bridge_active, bridge_moving, threshold = _pieces(
        activity, edges, timer, smooth
    )
    if invalid_time:
        groups, bridge_active, bridge_moving = [], 0.0, 0.0
        gain = loss = None
        elevation_seconds = 0.0
    _motion(groups, method, threshold)
    if activity.sport in FOOT_SPORTS:
        _grades(groups, result.warnings)
    pieces = [p for group in groups for p in group]
    observed = sum(p.seconds for p in pieces) + bridge_active
    moving = sum(p.seconds for p in pieces if p.moving) + bridge_moving
    moving_method = "centred_10s_speed_5s_stop_timer_clipped"
    if not edges:
        moving = timer_value
        moving_method = "timer_fallback_no_motion_data"
    if invalid_time:
        moving = None
    distance_metric = base.get("distance_m")
    distance = (
        distance_metric.value
        if distance_metric
        else (cumulative[-1] if edges else activity.source_summary.get("distance_m"))
    )
    coverage = min(1.0, observed / denominator) if denominator else None
    if not edges:
        coverage = None
    if coverage is not None and coverage < 0.99:
        result.warnings.append("partial_moving_coverage")

    def metric(name, value, unit, method_name, coverage=None, **details):
        result.metrics[name] = Metric(
            value=value, unit=unit, method=method_name, coverage=coverage, details=details
        )

    metric(
        "moving_time_s",
        moving,
        "s",
        moving_method,
        coverage,
        threshold_mps=threshold,
        speed_window_s=10,
        minimum_stop_s=5,
        observed_active_s=observed,
        bridged_moving_s=bridge_moving,
        distance_method=method,
    )
    metric(
        "average_moving_speed_mps",
        distance / moving if distance is not None and moving else None,
        "m/s",
        "distance_over_moving",
        coverage,
        distance_coverage=distance_metric.coverage if distance_metric else None,
    )
    metric(
        "average_moving_pace_s_per_km",
        1000 * moving / distance if distance and moving else None,
        "s/km",
        "moving_over_distance",
        coverage,
        distance_coverage=distance_metric.coverage if distance_metric else None,
    )
    for name, value in (("elevation_gain_m", gain), ("elevation_loss_m", loss)):
        metric(
            name,
            value,
            "m",
            "median5_mean5_hysteresis",
            min(1, elevation_seconds / denominator) if denominator else None,
            deadband_m=ELEVATION_DEADBAND_M,
            altitude_source="unknown",
            valid_seconds=elevation_seconds,
        )
    if elevation_gap:
        result.warnings.append("elevation_bridged_active_gap")
    gap_seconds = sum(p.seconds for p in pieces if p.moving and p.ratio is not None)
    flat = sum(p.distance * p.ratio for p in pieces if p.moving and p.ratio is not None)
    metric(
        "average_gap_pace_s_per_km",
        1000 * gap_seconds / flat if flat else None,
        "s/km",
        "minetti_2002_running_cost",
        min(1, gap_seconds / moving) if moving else None,
        grade_window_m=GRADE_WINDOW_M,
        grade_limit=0.45,
        equivalent_flat_distance_m=flat,
        valid_moving_s=gap_seconds,
        walking_approximation=activity.sport in {"walking", "hiking"},
    )
    if moving and activity.sport in FOOT_SPORTS and gap_seconds < moving * 0.99:
        result.warnings.append("partial_gap_coverage")
    result.splits = {"km": _splits(groups, 1000.0), "mile": _splits(groups, 1609.344)}
    if charts:
        piece_by_index = {p.index: p for p in pieces}
        block = 0
        previous_presence = None
        for i, sample in enumerate(activity.samples):
            previous = piece_by_index.get(i - 1)
            p = piece_by_index.get(i)
            speed = p.speed if p and p.moving and p.speed > 0 else None
            timestamp = sample.time.timestamp() if sample.time else None
            range_index = bisect_right(timer.ends, timestamp) if timestamp is not None else 0
            active = not timer.explicit or (
                timestamp is not None
                and range_index < len(timer.ranges)
                and timer.ranges[range_index][0] <= timestamp
            )
            display_speed = sample.speed_mps if active else None
            if (
                display_speed is None
                and active
                and p is not None
                and timestamp is not None
                and p.start == timestamp
                and i + 1 < len(activity.samples)
                and activity.samples[i + 1].time is not None
                and p.end == activity.samples[i + 1].time.timestamp()
            ):
                display_speed = p.distance / p.seconds
            presence = (
                smooth[i] is not None,
                speed is not None,
                display_speed is not None,
                bool(p and p.ratio),
                bool(sample.heart_rate_bpm),
                sample.cadence_rpm is not None,
                sample.power_w is not None,
                location(sample) is not None,
            )
            if (
                i == 0
                or previous is None
                or previous.end != (sample.time.timestamp() if sample.time else None)
                or presence != previous_presence
            ):
                block += 1
            previous_presence = presence
            result.points.append(
                {
                    "sample_index": i,
                    "block": block,
                    "elapsed_s": (sample.time - activity.start).total_seconds()
                    if sample.time and activity.start
                    else None,
                    "distance_m": cumulative[i] if edges else None,
                    "altitude_m": smooth[i],
                    "pace_s_per_km": 1000 / speed if speed else None,
                    "speed_mps": display_speed,
                    "gap_pace_s_per_km": 1000 / (speed * p.ratio) if speed and p.ratio else None,
                    "heart_rate_bpm": sample.heart_rate_bpm or None,
                    "cadence_rpm": sample.cadence_rpm,
                    "power_w": sample.power_w,
                    "latitude": sample.latitude,
                    "longitude": sample.longitude,
                }
            )
    return result


def chart_stream(activity, axis="distance", max_points=2000):
    if axis not in {"time", "distance"} or not 2 <= max_points <= 2000:
        raise ValueError("Charts require time/distance and 2–2000 points")
    result = activity_stats(activity, charts=True)
    points = result.points
    key = "elapsed_s" if axis == "time" else "distance_m"
    values = [p[key] for p in points]
    selection = "nearest_axis"
    if len(points) > max_points:
        usable = (
            all(x is not None for x in values)
            and values[-1] > values[0]
            and all(b >= a for a, b in zip(values, values[1:], strict=False))
        )
        if usable:
            indices = {0, len(points) - 1}
            for i in range(1, max_points - 1):
                target = values[0] + (values[-1] - values[0]) * i / (max_points - 1)
                j = bisect_left(values, target)
                if j and abs(values[j - 1] - target) <= abs(values[j] - target):
                    j -= 1
                indices.add(j)
        else:
            selection = "index_fallback"
            indices = {round(i * (len(points) - 1) / (max_points - 1)) for i in range(max_points)}
        points = [points[i] for i in sorted(indices)]
    return {
        "analysis_version": ANALYSIS_VERSION,
        "axis": axis,
        "selection": selection,
        "total_samples": len(activity.samples),
        "points": points,
        "warnings": sorted(set(result.warnings)),
    }
