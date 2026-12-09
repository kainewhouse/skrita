"""Fast, bounded GPS geometry for activity-list previews.

A block is an uninterrupted run of usable GPS samples. When the point budget
cannot represent every block, evenly spaced whole blocks are selected, including
first and last. Each retained block gets one point before remaining points are
allocated round-robin; blocks with two or more points retain both endpoints.
Single-point blocks remain isolated. Block IDs come from the original stream, so
omitting a block can never cause its neighbors to be joined by a client.
"""

from skrita.models import Sample

PREVIEW_VERSION = "1.0.0"


def _even_indices(length: int, count: int) -> list[int]:
    if count == 1:
        return [0]
    return [i * (length - 1) // (count - 1) for i in range(count)]


def activity_preview(activity_id: str, samples: list[Sample], max_points: int = 256) -> dict:
    """Return at most max_points samples with original indices and continuity IDs.

    `truncated` means one or more valid GPS samples were omitted. Coordinates
    and timestamps follow the validated canonical Sample model. Two adjacent
    untimed samples may connect; mixed or invalid time ordering breaks a block.
    """
    if not 2 <= max_points <= 512:
        raise ValueError("max_points must be between 2 and 512")

    blocks: list[list[tuple[int, Sample]]] = []
    previous: Sample | None = None
    valid_count = 0
    for index, sample in enumerate(samples):
        if sample.latitude is None or sample.longitude is None:
            previous = None
            continue
        valid_count += 1
        connected = previous is not None and sample.part == previous.part
        if connected and (sample.time is None) != (previous.time is None):
            connected = False
        if connected and sample.time is not None and previous.time is not None:
            delta = (sample.time - previous.time).total_seconds()
            connected = 0 < delta <= 30
        if not connected:
            blocks.append([])
        blocks[-1].append((index, sample))
        previous = sample

    chosen = _even_indices(len(blocks), min(len(blocks), max_points)) if blocks else []
    quotas = [1] * len(chosen)
    remaining = max_points - len(chosen)
    while remaining:
        changed = False
        for i, block_index in enumerate(chosen):
            if quotas[i] < len(blocks[block_index]):
                quotas[i] += 1
                remaining -= 1
                changed = True
                if not remaining:
                    break
        if not changed:
            break

    points = []
    for i, block_index in enumerate(chosen):
        block = blocks[block_index]
        indices = _even_indices(len(block), quotas[i])
        # A single point in the final block represents the end of the activity.
        if quotas[i] == 1 and i == len(chosen) - 1 and len(chosen) > 1:
            indices = [len(block) - 1]
        for position in indices:
            sample_index, sample = block[position]
            points.append(
                {
                    "sample_index": sample_index,
                    "block": block_index,
                    "latitude": sample.latitude,
                    "longitude": sample.longitude,
                }
            )
    return {
        "activity_id": activity_id,
        "preview_version": PREVIEW_VERSION,
        "total_samples": len(samples),
        "points": points,
        "truncated": len(points) < valid_count,
    }
