from datetime import timedelta

import pytest
from conftest import track

from not_strava.analysis import analyze
from not_strava.models import TimerInterval


def test_weighted_averages_include_zero_and_exclude_missing():
    activity = track(coords=[(0, 0), (5, 0), (50, 0)])
    activity.samples[2].time = activity.start + timedelta(seconds=10)
    activity.end = activity.samples[2].time
    activity.samples[0].power_w = 100
    activity.samples[1].power_w = 0
    activity.samples[2].power_w = None
    result = analyze(activity)
    assert result.metrics["average_power_w"].value == 10
    assert result.metrics["work_j"].value == 100
    activity.samples[1].power_w = None
    result = analyze(activity)
    assert result.metrics["average_power_w"].value == 100
    assert result.metrics["average_power_w"].coverage == 0.1


def test_elapsed_timer_pause_and_power_are_distinct():
    activity = track()
    activity.timer_intervals = [
        TimerInterval(start=activity.start, end=activity.start + timedelta(seconds=100)),
        TimerInterval(start=activity.start + timedelta(seconds=200), end=activity.end),
    ]
    result = analyze(activity)
    assert result.metrics["elapsed_s"].value == 300
    assert result.metrics["timer_s"].value == 200
    assert result.metrics["work_j"].value == 40000
    assert not any(e.kind == "power" and e.target == 300 for e in result.efforts)


def test_known_speed_distance_and_power_records():
    result = analyze(track())
    assert result.metrics["distance_m"].value == pytest.approx(1500, abs=0.1)
    best = next(e for e in result.efforts if e.kind == "distance" and e.target == 1000)
    assert best.value == pytest.approx(200, abs=0.1)
    assert next(e for e in result.efforts if e.kind == "power" and e.target == 300).value == 200


def test_gap_never_bridges_a_distance_record():
    activity = track(coords=[(i * 5, 0) for i in range(101)])
    for p in activity.samples[51:]:
        p.time += timedelta(seconds=100)
    activity.end = activity.samples[-1].time
    result = analyze(activity)
    assert not any(e.kind == "distance" for e in result.efforts)
    assert result.metrics["average_power_w"].coverage < 0.6


def test_recorded_distance_and_reset_provenance():
    activity = track()
    for i, p in enumerate(activity.samples):
        p.distance_m = i * 6
    result = analyze(activity)
    assert result.metrics["distance_m"].value == 1800
    assert result.metrics["distance_m"].method == "recorded_distance"
    activity.samples[-1].distance_m = 0
    result = analyze(activity)
    assert "distance_stream_reset_using_gps" in result.warnings
    assert all(not e.eligible for e in result.efforts if e.kind == "distance")


def test_no_sensors_remain_unknown():
    activity = track()
    for p in activity.samples:
        p.power_w = p.heart_rate_bpm = p.cadence_rpm = None
    result = analyze(activity)
    assert result.metrics["average_power_w"].value is None
    assert result.metrics["work_j"].value is None
    assert result.metrics["device_ascent_m"].value is None


def test_unclassified_sport_cannot_award_records():
    result = analyze(track(sport="other"))
    assert result.efforts
    assert not any(e.eligible for e in result.efforts)


def test_running_gps_spike_cannot_award_distance_records():
    activity = track(sport="running")
    activity.samples[150].longitude += 0.0005
    result = analyze(activity)
    assert "implausible_distance_jump" in result.warnings
    assert not any(e.eligible for e in result.efforts if e.kind == "distance")
