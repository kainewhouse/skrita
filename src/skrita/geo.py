"""Small pure geometry operations; no map service is needed for calculations."""

from bisect import bisect_left
from math import asin, cos, radians, sin, sqrt

Point = tuple[float, float]  # latitude, longitude
EARTH_RADIUS_M = 6_371_008.8


def haversine(a: Point, b: Point) -> float:
    lat1, lat2 = radians(a[0]), radians(b[0])
    dlat, dlon = lat2 - lat1, radians(b[1] - a[1])
    q = sin(dlat / 2) ** 2 + cos(lat1) * cos(lat2) * sin(dlon / 2) ** 2
    return 2 * EARTH_RADIUS_M * asin(min(1, sqrt(q)))


def cumulative(points: list[Point]) -> list[float]:
    result = [0.0]
    for a, b in zip(points, points[1:], strict=False):
        result.append(result[-1] + haversine(a, b))
    return result if points else []


def interpolate(a: Point, b: Point, fraction: float) -> Point:
    # Shortest longitude arc, including dateline crossings.
    delta_lon = (b[1] - a[1] + 180) % 360 - 180
    return (a[0] + fraction * (b[0] - a[0]), (a[1] + fraction * delta_lon + 180) % 360 - 180)


def resample(points: list[Point], spacing_m: float = 25, limit: int = 400) -> list[Point]:
    distances = cumulative(points)
    if len(points) < 2 or distances[-1] == 0:
        return points[:1]
    count = min(limit, max(2, int(distances[-1] / spacing_m) + 1))
    result = []
    for i in range(count):
        distance = distances[-1] * i / (count - 1)
        # x * i / i can exceed x by one ulp; clamp so the last point stays in range.
        index = min(len(distances) - 1, max(1, bisect_left(distances, distance)))
        span = distances[index] - distances[index - 1]
        fraction = (distance - distances[index - 1]) / span if span else 0
        result.append(interpolate(points[index - 1], points[index], fraction))
    return result


def ordered_close(a: list[Point], b: list[Point], tolerance_m: float) -> bool:
    """Thresholded discrete Frechet reachability in O(n*m) time, O(m) memory.

    Monotonic alignment enforces order and direction. It cannot prove which of
    two paths inside the GPS tolerance was used; that uncertainty is explicit.
    """
    if not a or not b:
        return False
    previous = [False] * len(b)
    for i, point in enumerate(a):
        current = [False] * len(b)
        for j, other in enumerate(b):
            reachable = (
                (i == 0 and j == 0)
                or previous[j]
                or (j > 0 and (current[j - 1] or previous[j - 1]))
            )
            current[j] = reachable and haversine(point, other) <= tolerance_m
        if not any(current):
            return False
        previous = current
    return previous[-1]


def project_fraction(point: Point, a: Point, b: Point) -> tuple[float, float]:
    """Nearest point on a short edge, returns fraction and separation in metres."""
    scale = cos(radians(point[0]))
    ax, ay = ((a[1] - point[1] + 180) % 360 - 180) * scale, a[0] - point[0]
    bx, by = ((b[1] - point[1] + 180) % 360 - 180) * scale, b[0] - point[0]
    dx, dy = bx - ax, by - ay
    fraction = max(0.0, min(1.0, -(ax * dx + ay * dy) / (dx * dx + dy * dy))) if dx or dy else 0.0
    return fraction, haversine(point, interpolate(a, b, fraction))


def gate_crossing(
    endpoint: Point, direction_a: Point, direction_b: Point, a: Point, b: Point
) -> tuple[float, float] | None:
    """Forward crossing of a perpendicular endpoint gate in a local tangent plane.

    Near an endpoint is insufficient: the recording must straddle the gate.
    A tiny numeric tolerance handles roundoff, not missing metres of a segment.
    """
    scale = cos(radians(endpoint[0]))

    def xy(point: Point):
        return (
            ((point[1] - endpoint[1] + 180) % 360 - 180) * scale * 111195,
            (point[0] - endpoint[0]) * 111195,
        )

    da, db = xy(direction_a), xy(direction_b)
    dx, dy = db[0] - da[0], db[1] - da[1]
    length = sqrt(dx * dx + dy * dy)
    if length < 0.01:
        return None
    ax, ay = xy(a)
    bx, by = xy(b)
    before, after = (ax * dx + ay * dy) / length, (bx * dx + by * dy) / length
    if before > 0.001 or after < -0.001 or after - before <= 0.001:
        return None
    fraction = max(0.0, min(1.0, -before / (after - before)))
    return fraction, haversine(endpoint, interpolate(a, b, fraction))
