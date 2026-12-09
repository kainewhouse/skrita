from datetime import UTC, datetime, timedelta

import pytest

from skrita.activity_preview import activity_preview
from skrita.models import Sample

BASE = datetime(2020, 1, 1, tzinfo=UTC)


def point(i, *, seconds=None, part=0):
    return Sample(latitude=40 + i / 10000, longitude=-105, time=seconds, part=part)


def test_bounded_deterministic_full_extent_and_original_indices():
    samples = [point(i, seconds=BASE + timedelta(seconds=i)) for i in range(1000)]
    result = activity_preview("fictional", samples, 12)
    assert result == activity_preview("fictional", samples, 12)
    assert result["preview_version"] == "1.0.0"
    assert result["total_samples"] == 1000
    assert result["truncated"]
    assert len(result["points"]) == 12
    assert [result["points"][0]["sample_index"], result["points"][-1]["sample_index"]] == [0, 999]
    assert {p["block"] for p in result["points"]} == {0}


def test_continuity_gaps_parts_missing_and_untimed_geometry():
    samples = [
        point(0),
        point(1),
        point(2, seconds=BASE),
        point(3, seconds=BASE + timedelta(seconds=30)),
        point(4, seconds=BASE + timedelta(seconds=61)),
        point(5, seconds=BASE + timedelta(seconds=61)),
        point(6, seconds=BASE + timedelta(seconds=60)),
        point(7, seconds=BASE + timedelta(seconds=61), part=1),
        Sample(),
        point(8),
    ]
    result = activity_preview("fictional", samples)
    assert [p["block"] for p in result["points"]] == [0, 0, 1, 1, 2, 3, 4, 5, 6]
    assert [p["sample_index"] for p in result["points"]] == [0, 1, 2, 3, 4, 5, 6, 7, 9]
    assert not result["truncated"]


def test_omitted_blocks_never_connect_and_endpoints_survive_tight_budget():
    samples = [point(i, part=i // 2) for i in range(20)]
    result = activity_preview("fictional", samples, 4)
    assert [p["sample_index"] for p in result["points"]] == [0, 6, 12, 19]
    assert [p["block"] for p in result["points"]] == [0, 3, 6, 9]
    assert result["truncated"]
    result = activity_preview("fictional", samples[:4], 4)
    assert [p["sample_index"] for p in result["points"]] == [0, 1, 2, 3]
    assert [p["block"] for p in result["points"]] == [0, 0, 1, 1]


def test_empty_and_invalid_bounds():
    assert activity_preview("fictional", [Sample()])["points"] == []
    assert not activity_preview("fictional", [Sample()])["truncated"]
    for size in (1, 513):
        with pytest.raises(ValueError):
            activity_preview("fictional", [], size)
