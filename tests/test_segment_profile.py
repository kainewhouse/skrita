from datetime import UTC, datetime, timedelta

import pytest

from skrita.models import Activity, Sample, TimerInterval
from skrita.segment_profile import segment_profile


def test_fractional_boundaries_and_timer_weighted_sensors():
    start = datetime(2020, 1, 1, tzinfo=UTC)
    samples = [
        Sample(
            time=start + timedelta(seconds=i * 10),
            latitude=40,
            longitude=-105 + i * 0.001,
            altitude_m=100 + i * 10,
            heart_rate_bpm=100 + i * 10,
            power_w=0,
        )
        for i in range(3)
    ]
    activity = Activity(
        name="Test",
        sport="cycling",
        source_format="fit",
        parser_version="1",
        samples=samples,
        timer_intervals=[
            TimerInterval(start=start + timedelta(seconds=5), end=start + timedelta(seconds=10))
        ],
    )
    result = segment_profile(
        activity,
        {
            "id": "test",
            "start": (start + timedelta(seconds=5)).isoformat(),
            "end": (start + timedelta(seconds=15)).isoformat(),
        },
    )
    assert result["points"][0]["elapsed_s"] == 0
    assert result["points"][-1]["elapsed_s"] == 10
    assert result["rise_m"] == pytest.approx(10)
    assert result["average_heart_rate_bpm"] == 100
    assert result["average_power_w"] == 0
    assert result["average_cadence_rpm"] is None


def test_gap_rejected():
    start = datetime(2020, 1, 1, tzinfo=UTC)
    samples = [
        Sample(time=start + timedelta(seconds=i), latitude=40, longitude=-105, part=part)
        for i, part in [(0, 0), (10, 0), (20, 1), (30, 1)]
    ]
    activity = Activity(name="Test", source_format="fit", parser_version="1", samples=samples)
    with pytest.raises(ValueError):
        segment_profile(
            activity,
            {
                "id": "test",
                "start": start.isoformat(),
                "end": (start + timedelta(seconds=30)).isoformat(),
            },
        )


def test_dateline_endpoint_and_interval_sensors():
    start = datetime(2020, 1, 1, tzinfo=UTC)
    samples = [
        Sample(
            time=start + timedelta(seconds=i * 10),
            latitude=0,
            longitude=lon,
            altitude_m=alt,
            heart_rate_bpm=hr,
        )
        for i, (lon, alt, hr) in enumerate(
            [(179.999, 100, 0), (-179.999, None, 130), (-179.998, 120, 140)]
        )
    ]
    activity = Activity(
        name="Test", sport="cycling", source_format="fit", parser_version="1", samples=samples
    )
    result = segment_profile(
        activity,
        {"id": "x", "start": start.isoformat(), "end": (start + timedelta(seconds=20)).isoformat()},
    )
    assert result["points"][0]["altitude_m"] == 100
    assert result["points"][0]["heart_rate_bpm"] is None
    assert result["points"][1]["heart_rate_bpm"] == 130
    assert abs(result["points"][1]["longitude"]) > 179
    half = segment_profile(
        activity,
        {
            "id": "x",
            "start": (start + timedelta(seconds=5)).isoformat(),
            "end": (start + timedelta(seconds=10)).isoformat(),
        },
    )
    assert abs(half["points"][0]["longitude"]) > 179


def test_downsampling_preserves_missing_sensor_break():
    start = datetime(2020, 1, 1, tzinfo=UTC)
    samples = [
        Sample(
            time=start + timedelta(seconds=i),
            latitude=40,
            longitude=-105 + i * 0.00001,
            heart_rate_bpm=None if i == 501 else 120,
        )
        for i in range(1001)
    ]
    activity = Activity(
        name="Test", sport="cycling", source_format="fit", parser_version="1", samples=samples
    )
    result = segment_profile(
        activity,
        {
            "id": "x",
            "start": start.isoformat(),
            "end": (start + timedelta(seconds=1000)).isoformat(),
        },
    )
    assert len(result["points"]) == 400
    assert any(p["heart_rate_bpm"] is None for p in result["points"][:-1])
