"""Conservative whole-route grouping and directed personal segment matching."""

from dataclasses import dataclass
from datetime import datetime

from not_strava.analysis import location, speed_ceiling, valid_dt
from not_strava.geo import (
    Point,
    cumulative,
    gate_crossing,
    haversine,
    interpolate,
    ordered_close,
    resample,
)
from not_strava.models import Activity

MATCH_VERSION = "1.3.0"
ROUTE_TOLERANCE_M = 35.0
SEGMENT_TOLERANCE_M = 25.0


def route_geometry(activity: Activity) -> list[Point] | None:
    if len(activity.samples) < 3 or activity.warnings:
        return None
    for a, b in zip(activity.samples, activity.samples[1:], strict=False):
        if not location(a) or not location(b) or not valid_dt(a, b):
            return None
        if haversine(location(a), location(b)) / valid_dt(a, b) > speed_ceiling(activity.sport):
            return None
    points = [location(p) for p in activity.samples]
    return points if cumulative(points)[-1] >= 100 else None


def same_route(a: list[Point], b: list[Point], tolerance_m: float = ROUTE_TOLERANCE_M) -> bool:
    if len(a) < 2 or len(b) < 2:
        return False
    da, db = cumulative(a)[-1], cumulative(b)[-1]
    if min(da, db) < 100 or abs(da - db) / max(da, db) > 0.08:
        return False
    if haversine(a[0], b[0]) > tolerance_m or haversine(a[-1], b[-1]) > tolerance_m:
        return False
    # Equal normalized spacing bounds discretization error for long routes while
    # preserving original length for the preceding check.
    count = max(2, min(400, int(max(da, db) / 20) + 1))
    return ordered_close(
        resample(a, da / (count - 1), count), resample(b, db / (count - 1), count), tolerance_m
    )


@dataclass(frozen=True)
class Crossing:
    edge: int
    fraction: float
    separation_m: float
    time: datetime
    interval_s: float
    point: Point


@dataclass(frozen=True)
class SegmentMatch:
    start: datetime
    end: datetime
    elapsed_s: float
    distance_m: float
    uncertainty_s: float
    eligible: bool
    diagnostics: dict


def crossings(
    activity: Activity, endpoint: Point, direction_a: Point, direction_b: Point, tolerance_m: float
) -> list[Crossing]:
    candidates, cluster = [], []
    for index, (a, b) in enumerate(zip(activity.samples, activity.samples[1:], strict=False)):
        dt = valid_dt(a, b)
        if dt and location(a) and location(b):
            crossing = gate_crossing(endpoint, direction_a, direction_b, location(a), location(b))
            if (
                crossing is not None
                and crossing[1] <= tolerance_m
                and haversine(location(a), location(b)) / dt <= speed_ceiling(activity.sport)
            ):
                fraction, separation = crossing
                cluster.append(
                    Crossing(
                        index,
                        fraction,
                        separation,
                        a.time + (b.time - a.time) * fraction,
                        dt,
                        interpolate(location(a), location(b), fraction),
                    )
                )
                continue
        if cluster:
            candidates.append(min(cluster, key=lambda c: (c.separation_m, c.time)))
            cluster = []
    if cluster:
        candidates.append(min(cluster, key=lambda c: (c.separation_m, c.time)))
    return candidates


def match_segment(
    activity: Activity, reference: list[Point], tolerance_m: float = SEGMENT_TOLERANCE_M
) -> list[SegmentMatch]:
    if len(reference) < 2 or "non_monotonic_timestamps" in activity.warnings:
        return []
    reference_length = cumulative(reference)[-1]
    if reference_length < 50:
        return []
    # Stationary samples at the definition boundary do not establish a direction.
    first_direction = next((p for p in reference[1:] if haversine(reference[0], p) >= 1), None)
    last_direction = next(
        (p for p in reversed(reference[:-1]) if haversine(reference[-1], p) >= 1), None
    )
    if first_direction is None or last_direction is None:
        return []
    starts = crossings(activity, reference[0], reference[0], first_direction, min(15, tolerance_m))
    ends = crossings(activity, reference[-1], last_direction, reference[-1], min(15, tolerance_m))
    results, consumed_until = [], None
    ref = resample(reference, spacing_m=10, limit=500)
    for start in starts:
        if consumed_until and start.time < consumed_until:
            continue
        # First valid chronological finish; never select the fastest pairing.
        for end in ends:
            if end.time <= start.time or end.edge < start.edge:
                continue
            samples = activity.samples[start.edge : end.edge + 2]
            if any(
                not valid_dt(a, b) or not location(a) or not location(b)
                for a, b in zip(samples, samples[1:], strict=False)
            ):
                continue
            if any(
                haversine(location(a), location(b)) / valid_dt(a, b) > speed_ceiling(activity.sport)
                for a, b in zip(samples, samples[1:], strict=False)
            ):
                continue
            points = (
                [start.point]
                + [location(p) for p in activity.samples[start.edge + 1 : end.edge + 1]]
                + [end.point]
            )
            distance = cumulative(points)[-1]
            if abs(distance - reference_length) > max(20, reference_length * 0.10):
                continue
            if not ordered_close(ref, resample(points, spacing_m=10, limit=500), tolerance_m):
                continue
            uncertainty = start.interval_s + end.interval_s
            results.append(
                SegmentMatch(
                    start.time,
                    end.time,
                    (end.time - start.time).total_seconds(),
                    distance,
                    uncertainty,
                    max(start.interval_s, end.interval_s) <= 10
                    and activity.sport != "other"
                    and not activity.sport.isdigit(),
                    {
                        "method": MATCH_VERSION,
                        "tolerance_m": tolerance_m,
                        "start_separation_m": start.separation_m,
                        "end_separation_m": end.separation_m,
                        "start_sample": start.edge,
                        "end_sample": end.edge + 1,
                        "timing_policy": "elapsed_including_stops",
                        "validation": "synthetic_only",
                    },
                )
            )
            consumed_until = end.time
            break
    return results
