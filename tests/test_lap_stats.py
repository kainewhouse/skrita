from datetime import timedelta

import pytest
from conftest import track

import skrita.lap_stats as lap_module
from skrita.activity_stats import activity_stats
from skrita.lap_stats import LAP_STATS_VERSION, lap_stats
from skrita.models import Lap, TimerInterval


def recording(distances, *, step_s=1, sport="running", altitude=None):
    activity = track(coords=[(d, 0) for d in distances], step_s=step_s, sport=sport)
    for i, point in enumerate(activity.samples):
        point.distance_m = distances[i]
        point.altitude_m = altitude[i] if altitude is not None else 100
    return activity


def at(activity, seconds):
    return activity.start + timedelta(seconds=seconds)


def lap(activity, start, end, **totals):
    return Lap(start=at(activity, start), end=at(activity, end), **totals)


def metric(row, name):
    return row["metrics"][name]


def value(row, name):
    return metric(row, name)["value"]


def test_fractional_shared_boundaries_preserve_source_and_do_not_double_count():
    activity = recording([i * 10 for i in range(6)])
    for i, point in enumerate(activity.samples):
        point.heart_rate_bpm = 100 + 20 * i
        point.power_w = 100 * i
    activity.laps = [
        lap(activity, 0.25, 2.5, elapsed_s=900, timer_s=2.25, distance_m=999),
        lap(activity, 2.5, 4.75),
    ]
    before = activity.model_dump(mode="json")
    result = lap_stats(activity)
    first, second = result["laps"]
    assert result["version"] == LAP_STATS_VERSION == "1.0.0"
    assert result["analysis_version"] == "1.3.0"
    assert first["ordinal"] == 1 and second["ordinal"] == 2
    assert first["source"] == before["laps"][0]
    assert first["source"]["elapsed_s"] == 900
    assert activity.model_dump(mode="json") == before
    for row in (first, second):
        assert value(row, "elapsed_s") == 2.25
        assert value(row, "moving_time_s") == 2.25
        assert value(row, "distance_m") == pytest.approx(22.5)
        assert value(row, "average_moving_pace_s_per_km") == pytest.approx(100)
        assert value(row, "average_gap_pace_s_per_km") == pytest.approx(100)
    assert value(first, "average_heart_rate_bpm") == pytest.approx(
        (0.75 * 100 + 120 + 0.5 * 140) / 2.25
    )
    assert value(second, "average_heart_rate_bpm") == pytest.approx(
        (0.5 * 140 + 160 + 0.75 * 180) / 2.25
    )
    assert (
        sum(metric(row, "average_power_w")["details"]["valid_seconds"] for row in result["laps"])
        == 4.5
    )


def test_zero_and_missing_sensors_last_sample_has_no_assumed_duration():
    activity = recording([0, 10, 20, 30, 40])
    for point, hr, cadence, power in zip(
        activity.samples,
        [0, None, 120, 180, 300],
        [0, None, 80, 80, 200],
        [0, None, 200, 400, 10000],
        strict=True,
    ):
        point.heart_rate_bpm, point.cadence_rpm, point.power_w = hr, cadence, power
    activity.laps = [lap(activity, 0, 4)]
    row = lap_stats(activity)["laps"][0]
    assert value(row, "average_heart_rate_bpm") == 150
    assert metric(row, "average_heart_rate_bpm")["coverage"] == 0.5
    assert value(row, "average_cadence_rpm") == pytest.approx(160 / 3)
    assert value(row, "average_power_w") == 200
    assert metric(row, "average_power_w")["coverage"] == 0.75
    assert "partial_heart_rate_bpm_coverage" in row["warnings"]


def test_timer_union_clips_lap_boundaries_and_excludes_pause_exposure():
    activity = recording([5 * i for i in range(11)])
    activity.timer_intervals = [
        TimerInterval(start=at(activity, 0.5), end=at(activity, 3)),
        TimerInterval(start=at(activity, 1), end=at(activity, 2)),
        TimerInterval(start=at(activity, 7), end=at(activity, 9.5)),
    ]
    activity.laps = [lap(activity, 0, 10), lap(activity, 1.25, 8.25)]
    first, second = lap_stats(activity)["laps"]
    for row, seconds in ((first, 5), (second, 3)):
        assert value(row, "active_time_s") == seconds
        assert value(row, "moving_time_s") == seconds
        assert value(row, "distance_m") == pytest.approx(seconds * 5)
        assert metric(row, "average_power_w")["details"]["valid_seconds"] == seconds
        assert metric(row, "average_power_w")["coverage"] == 1
        assert metric(row, "moving_time_s")["coverage"] == 1


def test_a_lap_entirely_inside_a_known_timer_pause_is_stopped_not_missing():
    activity = recording([5 * i for i in range(11)])
    activity.timer_intervals = [TimerInterval(start=at(activity, 0), end=at(activity, 3))]
    activity.laps = [lap(activity, 4, 8)]
    row = lap_stats(activity)["laps"][0]
    assert value(row, "active_time_s") == 0
    assert value(row, "moving_time_s") == 0
    assert value(row, "distance_m") == 0
    assert value(row, "average_power_w") is None
    assert value(row, "average_gap_pace_s_per_km") is None


def test_long_odometer_bridge_has_no_sensor_or_gap_exposure():
    activity = recording([0, 50, 500, 550], step_s=10)
    activity.samples[2].time = at(activity, 100)
    activity.samples[3].time = activity.end = at(activity, 110)
    activity.laps = [lap(activity, 0, 110)]
    row = lap_stats(activity)["laps"][0]
    assert value(row, "distance_m") == 550
    assert value(row, "moving_time_s") == 110
    assert metric(row, "distance_m")["details"]["bridged_distance_m"] == 450
    assert metric(row, "average_power_w")["coverage"] == pytest.approx(20 / 110)
    assert metric(row, "average_gap_pace_s_per_km")["coverage"] == pytest.approx(20 / 110)
    assert "lap_bridged_recorded_distance" in row["warnings"]
    activity.timer_intervals = [
        TimerInterval(start=at(activity, 0), end=at(activity, 10)),
        TimerInterval(start=at(activity, 20), end=at(activity, 30)),
        TimerInterval(start=at(activity, 100), end=at(activity, 110)),
    ]
    row = lap_stats(activity)["laps"][0]
    assert value(row, "distance_m") == 150
    assert value(row, "moving_time_s") == 30
    assert metric(row, "average_power_w")["coverage"] == pytest.approx(2 / 3)


def test_valid_sensor_edges_do_not_depend_on_motion_or_gps():
    activity = recording([0, 5, 10], step_s=10)
    activity.laps = [lap(activity, 0, 20)]
    for point in activity.samples:
        point.distance_m = point.latitude = point.longitude = None
    row = lap_stats(activity)["laps"][0]
    assert value(row, "average_heart_rate_bpm") == 140
    assert metric(row, "average_heart_rate_bpm")["coverage"] == 1
    assert value(row, "moving_time_s") is None
    assert value(row, "distance_m") is None
    activity.laps[0].timer_s = 15
    row = lap_stats(activity)["laps"][0]
    assert value(row, "moving_time_s") == 15
    assert metric(row, "moving_time_s")["method"] == "timer_fallback_no_motion_data"
    assert "unlocated_timer_pauses" in row["warnings"]
    assert (
        metric(row, "average_heart_rate_bpm")["details"]["coverage_basis"]
        == "lap_wall_clock_bounds"
    )


def test_implausible_motion_and_part_breaks_do_not_erase_valid_sensor_edges():
    activity = recording([0, 50, 1000], step_s=10)
    activity.laps = [lap(activity, 0, 20)]
    row = lap_stats(activity)["laps"][0]
    assert value(row, "distance_m") == 50
    assert metric(row, "moving_time_s")["coverage"] == 0.5
    assert metric(row, "average_power_w")["coverage"] == 1
    assert "implausible_distance_jump" in row["warnings"]
    activity.samples[-1].part = 1
    row = lap_stats(activity)["laps"][0]
    assert metric(row, "average_power_w")["coverage"] == 0.5


def test_missing_and_invalid_lap_bounds_never_infer_timestamps_from_totals():
    activity = recording([0, 10, 20])
    activity.laps = [
        Lap(elapsed_s=2, timer_s=2, distance_m=20),
        Lap(start=activity.start, elapsed_s=2, timer_s=2),
        lap(activity, 1, 1),
        lap(activity, 2, 1),
    ]
    result = lap_stats(activity)
    assert len(result["laps"]) == 4
    for row in result["laps"]:
        assert all(m["value"] is None for m in row["metrics"].values())
    assert "missing_lap_bounds" in result["laps"][0]["warnings"]
    assert "invalid_lap_bounds" in result["laps"][3]["warnings"]


def test_untimed_samples_and_invalid_activity_time_remain_unknown():
    activity = recording([0, 10, 20])
    activity.laps = [lap(activity, 0, 2)]
    for point in activity.samples:
        point.time = None
    row = lap_stats(activity)["laps"][0]
    assert value(row, "elapsed_s") == 2
    assert value(row, "moving_time_s") is None
    assert value(row, "average_power_w") is None
    assert metric(row, "average_power_w")["coverage"] == 0
    activity = recording([0, 10, 20])
    activity.laps = [lap(activity, 0, 2)]
    activity.samples[1].time = activity.samples[0].time
    row = lap_stats(activity)["laps"][0]
    assert "invalid_time_activity_stats" in row["warnings"]
    assert value(row, "elapsed_s") == 2
    assert value(row, "average_power_w") is None
    assert metric(row, "average_power_w")["coverage"] is None


def test_whole_activity_motion_and_grade_preparation_not_restarted_per_lap():
    activity = recording([0] * 11)
    activity.laps = [lap(activity, 0, 4), lap(activity, 4, 10)]
    rows = lap_stats(activity)["laps"]
    # A four-second isolated recording would use the short-stop exception; a
    # four-second lap inside a long stationary recording must stay stopped.
    assert [value(row, "moving_time_s") for row in rows] == [0, 0]
    distances = [i * 3 for i in range(201)]
    altitude = [100 + 0.05 * d if d < 300 else 145 - 0.1 * d for d in distances]
    activity = recording(distances, altitude=altitude)
    activity.laps = [lap(activity, 0, 100.25), lap(activity, 100.25, 200)]
    rows = lap_stats(activity)["laps"]
    full = activity_stats(activity)
    assert sum(value(row, "moving_time_s") for row in rows) == full.metrics["moving_time_s"].value
    assert sum(
        metric(row, "average_gap_pace_s_per_km")["details"]["equivalent_flat_distance_m"]
        for row in rows
    ) == pytest.approx(
        full.metrics["average_gap_pace_s_per_km"].details["equivalent_flat_distance_m"]
    )
    assert (
        sum(metric(row, "average_gap_pace_s_per_km")["details"]["valid_moving_s"] for row in rows)
        == full.metrics["average_gap_pace_s_per_km"].details["valid_moving_s"]
    )


@pytest.mark.parametrize("sport", ["cycling", "alpine_skiing", "indoor_running"])
def test_nonfoot_gap_is_null_not_zero(sport):
    activity = recording([i * 5 for i in range(21)], sport=sport)
    activity.laps = [lap(activity, 0, 20)]
    row = lap_stats(activity)["laps"][0]
    assert value(row, "average_gap_pace_s_per_km") is None
    assert metric(row, "average_gap_pace_s_per_km")["coverage"] is None


def test_unlocated_pause_totals_do_not_fabricate_sensor_clipping():
    activity = recording([i * 5 for i in range(21)])
    activity.source_summary["timer_s"] = 12
    activity.laps = [lap(activity, 0, 20, timer_s=10)]
    row = lap_stats(activity)["laps"][0]
    assert value(row, "active_time_s") == 10
    assert value(row, "moving_time_s") == 20
    assert "unlocated_timer_pauses" in row["warnings"]
    assert metric(row, "average_power_w")["details"]["valid_seconds"] == 20
    assert metric(row, "average_power_w")["coverage"] == 1


def test_overlapping_outside_and_invalid_timer_windows_are_explicit():
    activity = recording([i * 5 for i in range(11)])
    activity.laps = [lap(activity, -1, 6), lap(activity, 5, 11, timer_s=99)]
    rows = lap_stats(activity)["laps"]
    assert all("overlapping_lap_windows" in row["warnings"] for row in rows)
    assert all("lap_outside_activity_bounds" in row["warnings"] for row in rows)
    assert "invalid_lap_timer_total" in rows[1]["warnings"]
    assert metric(rows[0], "average_power_w")["coverage"] == pytest.approx(6 / 7)
    activity.timer_intervals = [TimerInterval(start=at(activity, 0), end=at(activity, 0))]
    row = lap_stats(activity)["laps"][0]
    assert "invalid_timer_intervals" in row["warnings"]
    assert value(row, "moving_time_s") is None


def test_no_laps_returns_before_any_activity_preparation(monkeypatch):
    def unexpected(*args):
        pytest.fail("No laps should not prepare full-activity streams")

    monkeypatch.setattr(lap_module, "_prepare", unexpected)
    assert lap_stats(recording([0, 10, 20])) == {
        "version": "1.0.0",
        "analysis_version": "1.3.0",
        "warnings": [],
        "laps": [],
    }


def test_many_laps_share_a_single_preparation(monkeypatch):
    calls = []
    original = lap_module._prepare

    def count_preparation(*args):
        calls.append(1)
        return original(*args)

    monkeypatch.setattr(lap_module, "_prepare", count_preparation)
    activity = recording([5 * i for i in range(1001)])
    activity.laps = [lap(activity, i * 10, (i + 1) * 10) for i in range(100)]
    rows = lap_stats(activity)["laps"]
    assert calls == [1]
    assert len(rows) == 100
    assert sum(value(row, "moving_time_s") for row in rows) == 1000
