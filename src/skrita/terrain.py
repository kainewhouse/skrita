"""Estimated sustained changes of direction in the recorded elevation, evaluated on demand."""

from skrita.activity_stats import Timer, smooth_heights
from skrita.analysis import valid_dt

TERRAIN_VERSION = "1.0.0"
REVERSAL_M = 30.0


def _turns(block):
    """Confirm a peak or valley only after a 30 m reversal. Keep the actual extreme."""
    low = high = block[0]
    direction = 0
    for point in block[1:]:
        z = point[1]
        if direction == 0:
            if z < low[1]:
                low = point
            if z > high[1]:
                high = point
            if high[1] - low[1] >= REVERSAL_M:
                direction = 1 if low[0] < high[0] else -1
                yield low if direction == 1 else high
        elif direction == 1:
            if z > high[1]:
                high = point
            elif high[1] - z >= REVERSAL_M:
                yield high
                direction, low = -1, point
        elif z < low[1]:
            low = point
        elif z - low[1] >= REVERSAL_M:
            yield low
            direction, high = 1, point
    if direction:
        yield high if direction == 1 else low


def terrain_legs(activity):
    timer = Timer(activity)
    legs, block = [], []

    def finish():
        if len(block) >= 2:
            raw = [activity.samples[i].altitude_m for i in block]
            turns = list(_turns(list(zip(block, smooth_heights(raw), strict=True))))
            for (i, z0), (j, z1) in zip(turns, turns[1:], strict=False):
                start, end = activity.samples[i].time, activity.samples[j].time
                seconds = (end - start).total_seconds()
                if seconds >= 30:
                    legs.append(
                        dict(
                            start=start.isoformat(),
                            end=end.isoformat(),
                            duration_s=seconds,
                            rise_m=round(z1 - z0, 1),
                            vertical_m_per_hour=round((z1 - z0) * 3600 / seconds, 1),
                        )
                    )
        block.clear()

    for i, sample in enumerate(activity.samples):
        if sample.altitude_m is None or not sample.time:
            finish()
            continue
        if block:
            previous = activity.samples[i - 1]
            dt = valid_dt(previous, sample)
            if (
                not dt
                or timer.seconds(previous.time.timestamp(), sample.time.timestamp()) < dt - 1e-6
                or abs(sample.altitude_m - previous.altitude_m) > 20 * dt
            ):
                finish()
        block.append(i)
    finish()
    return dict(version=TERRAIN_VERSION, reversal_m=REVERSAL_M, legs=legs[:100], total=len(legs))
