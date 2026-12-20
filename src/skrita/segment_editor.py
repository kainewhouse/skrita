"""Bounded original-index GPS geometry for choosing a segment."""

from skrita.analysis import ANALYSIS_VERSION, location, valid_dt
from skrita.geo import haversine


def segment_geometry(library, id_, start_index=None, end_index=None, max_points=2000):
    if not 2 <= max_points <= 2000:
        raise ValueError("max_points must be between 2 and 2000")
    row, activity = library.activity(id_)
    samples = activity.samples
    for index in (start_index, end_index):
        if index is not None and not 0 <= index < len(samples):
            raise ValueError("Endpoint index is outside the recording")
    if start_index is not None and end_index is not None and start_index >= end_index:
        raise ValueError("Choose ordered segment endpoints")

    # Pin requested endpoints and both ends of the recording before thinning.
    required = {i for i in (start_index, end_index) if i is not None}
    budget = min(max_points, len(samples))
    indices = set(required)
    if budget:
        for i in (0, len(samples) - 1):
            if len(indices) < budget:
                indices.add(i)
        remaining = budget - len(indices)
        for i in range(1, remaining + 1):
            indices.add(round(i * (len(samples) - 1) / (remaining + 1)))
        # Resolve collisions with requested endpoints without losing either boundary.
        for i in range(len(samples)):
            if len(indices) == budget:
                break
            indices.add(i)

    # Block boundaries match the creation validation, including untimed geometry.
    points = []
    block = -1
    previous = None
    distance = 0.0
    for index, sample in enumerate(samples):
        position = location(sample)
        connected = previous is not None and position is not None and sample.part == previous.part
        if connected and (sample.time is not None or previous.time is not None):
            connected = valid_dt(previous, sample) is not None
        if not connected:
            block += 1
        elif position is not None:
            distance += haversine(location(previous), position)
        previous = sample if position is not None else None
        if index not in indices:
            continue
        points.append(
            {
                "sample_index": index,
                "block": block,
                "elapsed_s": (sample.time - activity.start).total_seconds()
                if sample.time is not None and activity.start is not None
                else None,
                "distance_m": distance if position is not None else None,
                "altitude_m": sample.altitude_m,
                "pace_s_per_km": None,
                "gap_pace_s_per_km": None,
                "heart_rate_bpm": sample.heart_rate_bpm,
                "cadence_rpm": sample.cadence_rpm,
                "power_w": sample.power_w,
                "latitude": sample.latitude,
                "longitude": sample.longitude,
            }
        )
    return {
        "analysis_version": ANALYSIS_VERSION,
        "axis": "distance",
        "selection": "original_indices",
        "total_samples": len(samples),
        "points": points,
        "warnings": [],
        "stream_hash": row["stream_hash"],
        "sport": row["sport"],
    }
