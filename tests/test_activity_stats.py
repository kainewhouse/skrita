from datetime import timedelta

import pytest
from conftest import gpx_bytes, track
from fastapi.testclient import TestClient

from skrita.activity_stats import chart_stream, hysteresis, minetti_ratio
from skrita.analysis import analyze
from skrita.api import create_app
from skrita.config import Settings
from skrita.models import TimerInterval
from skrita.worker import Worker


def recorded(distances, step_s=1, sport="running", altitude=None):
    activity = track(coords=[(d, 0) for d in distances], step_s=step_s, sport=sport)
    for i, sample in enumerate(activity.samples):
        sample.distance_m = distances[i]
        sample.altitude_m = altitude[i] if altitude is not None else 100.0
    return activity


def value(activity, name):
    return analyze(activity).metrics[name].value


def test_constant_speed_flat_gap_exact_splits_and_partial():
    activity = recorded([i * 10.0 for i in range(251)])
    result = analyze(activity)
    assert result.version == "1.3.0"
    assert result.metrics["moving_time_s"].value == 250
    assert result.metrics["average_moving_pace_s_per_km"].value == 100
    assert result.metrics["average_gap_pace_s_per_km"].value == pytest.approx(100)
    assert [s.distance_m for s in result.splits["km"]] == pytest.approx([1000, 1000, 500])
    assert [s.elapsed_s for s in result.splits["km"]] == pytest.approx([100, 100, 50])
    assert [s.partial for s in result.splits["km"]] == [False, False, True]
    assert result.splits["mile"][0].distance_m == pytest.approx(1609.344)
    assert sum(s.distance_m for s in result.splits["mile"]) == pytest.approx(2500)
    assert all(s.average_heart_rate_bpm == 140 for s in result.splits["km"])


def test_stationary_jitter_and_a_long_stop():
    activity = track(coords=[(0.1 * (i % 2), 0) for i in range(101)], sport="running")
    assert value(activity, "moving_time_s") == 0
    activity = recorded([i * 3 for i in range(21)] + [60] * 20 + [60 + i * 3 for i in range(1, 21)])
    result = analyze(activity)
    # Centred window spreads stop transitions; a sustained stop is still removed.
    assert 40 <= result.metrics["moving_time_s"].value <= 48
    assert result.splits["km"][0].elapsed_s == 60
    assert result.splits["km"][0].moving_time_s < 60


def test_short_slow_run_counts_but_exact_five_seconds_does_not():
    short = recorded([0, 0, 0, 0, 0])
    assert value(short, "moving_time_s") == 4
    long = recorded([0, 0, 0, 0, 0, 0])
    assert value(long, "moving_time_s") == 0
    assert value(short, "average_moving_pace_s_per_km") is None


@pytest.mark.parametrize(
    "sport,threshold",
    [("running", 0.5), ("cross_country_skiing", 0.3), ("alpine_skiing", 0.3), ("cycling", 0.5)],
)
def test_sport_thresholds_and_exact_boundary(sport, threshold):
    activity = recorded([i * threshold for i in range(31)], sport=sport)
    assert value(activity, "moving_time_s") == 30
    activity = recorded([i * (threshold - 0.01) for i in range(31)], sport=sport)
    assert value(activity, "moving_time_s") == 0


def test_timer_clipping_overlap_partial_splits_and_gap_exclusion():
    activity = recorded([i * 10.0 for i in range(251)])

    def at(seconds):
        return activity.start + timedelta(seconds=seconds)

    activity.timer_intervals = [
        TimerInterval(start=at(0.5), end=at(100)),
        TimerInterval(start=at(50), end=at(100)),
        TimerInterval(start=at(200), end=at(250)),
    ]
    result = analyze(activity)
    assert result.metrics["moving_time_s"].value == 149.5
    assert sum(s.elapsed_s for s in result.splits["km"]) == 149.5
    assert [s.distance_m for s in result.splits["km"]] == pytest.approx([995, 500])
    assert [s.start_distance_m for s in result.splits["km"]] == pytest.approx([5, 2000])
    assert result.metrics["moving_time_s"].coverage == 1


def test_bridged_odometer_motion_never_enters_splits_or_gap():
    activity = recorded([0, 50, 100, 600, 650, 700], step_s=10)
    for p in activity.samples[3:]:
        p.time += timedelta(seconds=90)
    activity.end = activity.samples[-1].time
    result = analyze(activity)
    assert result.metrics["moving_time_s"].value == 140
    assert result.metrics["moving_time_s"].details["bridged_moving_s"] == 100
    assert sum(s.distance_m for s in result.splits["km"]) == 200
    assert sum(s.elapsed_s for s in result.splits["km"]) == 40
    assert result.metrics["average_gap_pace_s_per_km"].coverage == pytest.approx(40 / 140)


def test_missing_motion_uses_timer_only_and_unordered_time_is_unknown():
    activity = recorded([0, 5, 10])
    for p in activity.samples:
        p.distance_m = p.latitude = p.longitude = None
    assert value(activity, "moving_time_s") is None
    activity.source_summary["timer_s"] = 2
    metric = analyze(activity).metrics["moving_time_s"]
    assert metric.value == 2
    assert metric.method == "timer_fallback_no_motion_data"
    activity.samples[1].time = activity.samples[2].time
    result = analyze(activity)
    assert result.metrics["moving_time_s"].value is None
    assert result.splits == {"km": [], "mile": []}


def test_elevation_spike_noise_and_device_provenance():
    activity = recorded(
        list(range(101)), altitude=[100 + (0.5 if i % 2 else 0) for i in range(101)]
    )
    activity.samples[50].altitude_m = 1000
    activity.source_summary.update(ascent_m=42, descent_m=12)
    result = analyze(activity)
    assert result.metrics["elevation_gain_m"].value == 0
    assert result.metrics["elevation_loss_m"].value == 0
    assert result.metrics["device_ascent_m"].value == 42
    assert result.metrics["device_descent_m"].value == 12
    assert hysteresis([0, 2, 1, 5, 10, 9, 8, 5, 0]) == (10, 10)
    assert hysteresis([10, 8, 9, 7, 5]) == (0, 5)


def test_elevation_missing_parts_pauses_and_proven_active_gap():
    activity = recorded([0, 10, 20, 30], step_s=10, altitude=[100, 100, 200, 200])
    activity.samples[2].altitude_m = None
    result = analyze(activity)
    assert result.metrics["elevation_gain_m"].value == 0
    assert result.splits["km"][0].elevation_change_m is None
    activity.samples[2].altitude_m = 200
    for p in activity.samples[2:]:
        p.time += timedelta(seconds=100)
    activity.end = activity.samples[-1].time
    assert value(activity, "elevation_gain_m") == 0
    activity.timer_intervals = [TimerInterval(start=activity.start, end=activity.end)]
    assert value(activity, "elevation_gain_m") == 100
    assert "elevation_bridged_active_gap" in analyze(activity).warnings
    activity.samples[2].part = activity.samples[3].part = 1
    assert value(activity, "elevation_gain_m") == 0


@pytest.mark.parametrize("slope", [0.1, -0.1, 0.8])
def test_minetti_grade_direction_and_clamping(slope):
    ds = [i * 5.0 for i in range(401)]
    activity = recorded(ds, altitude=[100 + slope * d for d in ds])
    result = analyze(activity)
    gap = result.metrics["average_gap_pace_s_per_km"]
    assert gap.value == pytest.approx(200 / minetti_ratio(slope), rel=0.003)
    assert gap.coverage == 1
    assert ("gap_grade_clamped" in result.warnings) == (slope > 0.45)
    if slope > 0:
        assert result.metrics["elevation_gain_m"].value > 0
    else:
        assert result.metrics["elevation_loss_m"].value > 0


def test_gap_missing_elevation_and_nonfoot_sports_remain_null():
    activity = recorded([i * 5.0 for i in range(401)])
    for p in activity.samples:
        p.altitude_m = None
    result = analyze(activity)
    assert result.metrics["average_gap_pace_s_per_km"].value is None
    assert result.metrics["elevation_gain_m"].value is None
    for p in activity.samples:
        p.altitude_m = 10
    activity.sport = "cycling"
    assert value(activity, "average_gap_pace_s_per_km") is None


def test_split_sensor_duration_weighting_and_missing_zero_distinction():
    activity = recorded([0, 100, 200], step_s=10)
    activity.samples[0].heart_rate_bpm = 0
    activity.samples[1].heart_rate_bpm = 160
    activity.samples[0].cadence_rpm = 0
    activity.samples[1].cadence_rpm = 80
    split = analyze(activity).splits["km"][0]
    assert split.average_heart_rate_bpm == 160
    assert split.heart_rate_coverage == 0.5
    assert split.average_cadence_rpm == 40
    assert split.cadence_coverage == 1


@pytest.mark.parametrize("axis", ["time", "distance"])
def test_bounded_chart_alignment_endpoints_and_missing_values(axis):
    activity = recorded([i * 2.0 for i in range(3001)])
    activity.samples[0].heart_rate_bpm = None
    activity.samples[1500].part = 1
    chart = chart_stream(activity, axis, 75)
    points = chart["points"]
    assert len(points) <= 75
    assert points[0]["sample_index"] == 0
    assert points[-1]["sample_index"] == 3000
    assert points[0]["heart_rate_bpm"] is None
    assert len({p["block"] for p in points}) >= 2
    for p in points:
        sample = activity.samples[p["sample_index"]]
        assert p["latitude"] == sample.latitude
        assert p["elapsed_s"] == (sample.time - activity.start).total_seconds()


def test_chart_api_contract_bounds_deletion_and_list_stripping(tmp_path):
    with TestClient(
        create_app(Settings(tmp_path / "chart-api", access_token="synthetic-token"))
    ) as client:
        headers = {"Authorization": "Bearer synthetic-token", "X-Skrita-Client": "local"}
        client.post("/api/imports?filename=synthetic.gpx", content=gpx_bytes(), headers=headers)
        Worker(client.app.state.library).drain()
        listing = client.get("/api/activities", headers=headers).json()
        id_ = listing[0]["id"]
        assert "splits" not in listing[0]["analysis"]
        detail = client.get(f"/api/activities/{id_}", headers=headers).json()
        assert detail["analysis"]["splits"]["km"]
        path = f"/api/activities/{id_}/charts"
        assert client.get(path).status_code == 401
        chart = client.get(path + "?max_points=10", headers=headers).json()
        assert len(chart["points"]) <= 10
        assert chart["analysis_version"] == "1.3.0"
        assert chart["stream_hash"] == detail["analysis_input"]["stream_hash"]
        for query in ("max_points=2001", "max_points=1", "axis=bogus"):
            assert client.get(path + "?" + query, headers=headers).status_code == 422
        client.delete(f"/api/activities/{id_}", headers=headers)
        assert client.get(path, headers=headers).status_code == 404


def test_chart_null_sensor_runs_break_lines_without_breaking_all_hr_points():
    activity = recorded([i * 2.0 for i in range(101)])
    for sample in activity.samples:
        sample.altitude_m = None
    chart = chart_stream(activity)
    assert len({p["block"] for p in chart["points"][:-1]}) == 1
    activity.samples[50].heart_rate_bpm = None
    chart = chart_stream(activity, max_points=3)
    assert len({p["block"] for p in chart["points"]}) == 3


def test_gps_gap_never_creates_a_split_and_unknown_timer_pauses_are_visible():
    activity = track(coords=[(i * 5, 0) for i in range(101)], sport="running")
    for sample in activity.samples[51:]:
        sample.time += timedelta(seconds=60)
    activity.end = activity.samples[-1].time
    activity.source_summary["timer_s"] = 90
    result = analyze(activity)
    assert len(result.splits["km"]) == 2
    assert sum(s.elapsed_s for s in result.splits["km"]) == 99
    assert "moving_unlocated_timer_pauses" in result.warnings


def test_chart_axis_fallback_keeps_untimed_geometry_and_ends():
    activity = track()
    for sample in activity.samples:
        sample.time = None
    activity.start = activity.end = None
    chart = chart_stream(activity, max_points=10)
    assert chart["selection"] == "index_fallback"
    assert len(chart["points"]) == 10
    assert chart["points"][-1]["sample_index"] == 300
    assert all(p["distance_m"] is None and p["pace_s_per_km"] is None for p in chart["points"])


def test_chart_speed_uses_device_or_valid_active_interval():
    activity = recorded([0, 5, 10, 15, 20], sport="alpine_skiing")
    activity.samples[0].speed_mps = 0
    activity.samples[1].speed_mps = 7
    activity.timer_intervals = [
        TimerInterval(start=activity.start, end=activity.start + timedelta(seconds=2.5)),
        TimerInterval(start=activity.start + timedelta(seconds=3.5), end=activity.end),
    ]
    points = chart_stream(activity)["points"]
    assert [point["speed_mps"] for point in points] == [0, 7, None, None, None]
    activity.timer_intervals = []
    points = chart_stream(activity)["points"]
    assert [point["speed_mps"] for point in points] == [0, 7, 5, 5, None]
    activity.samples[3].time += timedelta(seconds=60)
    activity.samples[4].time += timedelta(seconds=60)
    activity.end = activity.samples[4].time
    points = chart_stream(activity)["points"]
    assert points[2]["speed_mps"] is None
