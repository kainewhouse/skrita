"""Read-time profile for a single directed segment traversal."""

from datetime import datetime

from skrita.activity_stats import Timer
from skrita.analysis import location, speed_ceiling, valid_dt
from skrita.geo import haversine
from skrita.geo import interpolate as interpolate_position
from skrita.models import Activity

SEGMENT_PROFILE_VERSION = "1.0.0"


def segment_profile(activity: Activity, effort: dict) -> dict:
    start = datetime.fromisoformat(effort["start"])
    end = datetime.fromisoformat(effort["end"])
    if start.tzinfo is None or end.tzinfo is None or end <= start:
        raise ValueError("Invalid effort boundaries")
    timer = Timer(activity)
    points = []
    distance = 0.0
    totals = {key: [0.0, 0.0] for key in ("heart_rate_bpm", "power_w", "cadence_rpm")}
    covered_until = start
    for a, b in zip(activity.samples, activity.samples[1:], strict=False):
        dt = valid_dt(a, b)
        if not dt or not location(a) or not location(b):
            continue
        lo, hi = max(start, a.time), min(end, b.time)
        if hi <= lo:
            continue
        step = haversine(location(a), location(b))
        if step / dt > speed_ceiling(activity.sport) or lo > covered_until:
            raise ValueError("Effort crosses an invalid recording gap")
        covered_until = hi
        f0 = (lo - a.time).total_seconds() / dt
        f1 = (hi - a.time).total_seconds() / dt
        active = timer.seconds(lo.timestamp(), hi.timestamp())
        for key, sums in totals.items():
            value = getattr(a, key)
            if value is not None and (key != "heart_rate_bpm" or value > 0):
                sums[0] += value * active
                sums[1] += active

        def point(fraction, position, a=a, b=b, active=active, hi=hi, lo=lo, step=step, dt=dt):
            def interpolate(field):
                x, y = getattr(a, field), getattr(b, field)
                if fraction == 0:
                    return x
                if fraction == 1:
                    return y
                return x + (y - x) * fraction if x is not None and y is not None else None

            fully_active = active >= (hi - lo).total_seconds() - 1e-6
            velocity = a.speed_mps if fully_active else None
            if velocity is None and fully_active:
                velocity = step / dt
            latitude, longitude = interpolate_position(location(a), location(b), fraction)
            return dict(
                distance_m=position,
                elapsed_s=(a.time - start).total_seconds() + dt * fraction,
                latitude=latitude,
                longitude=longitude,
                altitude_m=interpolate("altitude_m"),
                speed_mps=velocity,
                heart_rate_bpm=a.heart_rate_bpm if fully_active and a.heart_rate_bpm else None,
                power_w=a.power_w if fully_active else None,
                cadence_rpm=a.cadence_rpm if fully_active else None,
            )

        if not points:
            points.append(point(f0, distance))
        else:
            points[-1] = point(f0, distance)
        distance += step * (f1 - f0)
        points.append(point(f1, distance))
    if not points or covered_until < end:
        raise ValueError("Effort boundaries lack continuous samples")
    rise = (
        points[-1]["altitude_m"] - points[0]["altitude_m"]
        if points[-1]["altitude_m"] is not None and points[0]["altitude_m"] is not None
        else None
    )
    # The last point has no following interval from which to assign sensor data.
    fields = ("speed_mps", "heart_rate_bpm", "power_w", "cadence_rpm", "altitude_m")
    for field in fields[:4]:
        points[-1][field] = None
    if len(points) > 400:
        indices = [round(i * (len(points) - 1) / 399) for i in range(400)]
        reduced = [points[i].copy() for i in indices]
        for j in range(len(indices) - 1):
            for field in fields:
                if any(p[field] is None for p in points[indices[j] : indices[j + 1] + 1]):
                    reduced[j][field] = None
        points = reduced
    return dict(
        id=effort["id"],
        average_heart_rate_bpm=totals["heart_rate_bpm"][0] / totals["heart_rate_bpm"][1]
        if totals["heart_rate_bpm"][1]
        else None,
        average_power_w=totals["power_w"][0] / totals["power_w"][1]
        if totals["power_w"][1]
        else None,
        average_cadence_rpm=totals["cadence_rpm"][0] / totals["cadence_rpm"][1]
        if totals["cadence_rpm"][1]
        else None,
        rise_m=rise,
        grade_percent=rise * 100 / distance if rise is not None and distance else None,
        points=points,
    )
