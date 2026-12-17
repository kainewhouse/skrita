from datetime import UTC, date, datetime, timedelta

import pytest
from conftest import fit_bytes
from fastapi.testclient import TestClient

from skrita.api import create_app
from skrita.metadata import ConflictError, MetadataPatch
from skrita.models import Activity, Sample
from skrita.pace import (
    PacePlan,
    PaceSettingsInput,
    ThresholdPace,
    estimate_threshold,
    measure_pace,
    minetti_limit_grade,
    one_hour_speed,
    pace_zones,
    predict,
    riegel_time,
)
from skrita.worker import Worker

START = datetime(2026, 1, 1, 12, tzinfo=UTC)


def run(seconds=2000, speed=3.0, grade=0.0, altitude=True, sport="running", start=START):
    """Constant speed, one sample per second, with a recorded distance."""
    return Activity(
        name="Run",
        sport=sport,
        source_format="fit",
        parser_version="test",
        start=start,
        end=start + timedelta(seconds=seconds),
        samples=[
            Sample(
                time=start + timedelta(seconds=i),
                distance_m=i * speed,
                altitude_m=1000 + i * speed * grade if altitude else None,
            )
            for i in range(seconds + 1)
        ],
    )


def effort(distance_m, seconds, **extra):
    return {"distance_m": distance_m, "seconds": seconds} | extra


def test_flat_run_measures_its_own_pace():
    result = measure_pace(run())
    assert result.basis == "grade_adjusted"
    assert result.speed_seconds == [(3.0, pytest.approx(2000))]
    assert result.coverage == 1 and result.steep_s == 0 and result.warnings == []
    best = {e.distance_m: e.seconds for e in result.efforts}
    assert best[5000.0] == pytest.approx(5000 / 3)
    assert 10000.0 not in best


def test_climbs_get_credit_only_up_to_the_steep_limit():
    flat, gentle = measure_pace(run()), measure_pace(run(grade=0.04))
    limit, steep = measure_pace(run(grade=0.079)), measure_pace(run(grade=0.25))
    mile = lambda r: next(e.seconds for e in r.efforts if e.distance_m == 1609.344)  # noqa: E731
    assert mile(gentle) < mile(flat)
    # A hike up a wall must not read as a fast mile.
    assert mile(steep) == pytest.approx(1609.344 / (3.0 * 1.5), rel=0.02)
    assert mile(steep) == pytest.approx(mile(limit), rel=0.02)
    assert steep.steep_s > 1900 and sum(s for _, s in steep.speed_seconds) < 100
    assert 0.07 < minetti_limit_grade() < 0.09


def test_missing_altitude_treadmill_other_sports_and_bad_files():
    outdoor = measure_pace(run(altitude=False))
    assert outdoor.basis == "pace" and outdoor.warnings == ["no_elevation_data"]
    assert measure_pace(run(altitude=False, sport="indoor_running")).warnings == []
    assert measure_pace(run(sport="cycling")).warnings == ["no_pace_zones_for_sport"]
    assert "implausible_pace" in measure_pace(run(seconds=600, speed=9.0)).warnings
    broken = run()
    broken.samples[5].time = broken.samples[4].time
    assert measure_pace(broken).warnings == ["invalid_time"]
    empty = run()
    empty.samples = []
    assert measure_pace(empty).warnings == ["no_distance_data"]


def test_predictions_take_the_best_supported_time_within_range():
    assert riegel_time(1200, 5000, 10000) == pytest.approx(1200 * 2**1.06)
    results = {p["distance_m"]: p for p in predict([effort(5000.0, 1500), effort(10000.0, 3000)])}
    assert results[5000.0]["source"]["distance_m"] == 10000.0
    assert results[10000.0]["seconds"] == 3000
    # 42.2 km is more than 4.5 times 5 km but not 10 km.
    assert results[42195.0]["source"]["distance_m"] == 10000.0
    alone = predict([effort(5000.0, 1500)])
    assert alone[-1] == {
        "distance_m": 42195.0,
        "seconds": None,
        "pace_s_per_km": None,
        "source": None,
    }
    assert all(p["seconds"] is None for p in predict([effort(400.0, 60)]))


def test_threshold_is_the_pace_held_for_an_hour():
    assert one_hour_speed(3600, 12000) == pytest.approx(12000 / 3600)
    found = estimate_threshold([effort(12000.0, 3600), effort(5000.0, 1600), effort(400.0, 60)])
    assert found["threshold_s_per_km"] == pytest.approx(300)
    assert estimate_threshold([effort(1609.344, 400)]) is None


def test_zones_cover_every_second_and_bounds_belong_to_the_faster_zone():
    result = measure_pace(run(speed=3.0))
    zones = pace_zones(result, 1000 / 3.0 * 1.01, PacePlan())  # exactly 101% of threshold
    assert sum(z["seconds"] for z in zones) == pytest.approx(2000)
    assert zones[4]["seconds"] == pytest.approx(2000)
    assert zones[0]["slowest_s_per_km"] is None and zones[-1]["fastest_s_per_km"] is None


def test_plan_validation_and_dated_thresholds():
    for bounds in ((0.1, 0.5, 0.6, 0.7, 0.8, 0.9), (0, 0.5, 0.5, 0.7, 0.8, 0.9)):
        with pytest.raises(ValueError):
            PacePlan(zone_lower_bounds=bounds)
    early = ThresholdPace(effective_from=date(2026, 1, 1), threshold_s_per_km=300)
    late = ThresholdPace(effective_from=date(2026, 6, 1), threshold_s_per_km=280)
    plan = PacePlan(thresholds=[late, early])
    assert plan.threshold_for(date(2026, 5, 31)) == early
    assert plan.threshold_for(date(2026, 6, 1)) == late
    assert plan.threshold_for(date(2025, 12, 31)) is None and plan.threshold_for(None) is None
    with pytest.raises(ValueError):
        PacePlan(thresholds=[early, early])


def store_run(library, activity, name):
    """Import through the real pipeline as TCX."""
    points = "".join(
        f"<Trackpoint><Time>{p.time.isoformat()}</Time>"
        f"<AltitudeMeters>{p.altitude_m}</AltitudeMeters>"
        f"<DistanceMeters>{p.distance_m}</DistanceMeters></Trackpoint>"
        for p in activity.samples[::5]
    )
    data = (
        '<TrainingCenterDatabase xmlns="http://www.garmin.com/xmlschemas/'
        f'TrainingCenterDatabase/v2"><Activities><Activity Sport="Running"><Id>{name}</Id>'
        f'<Lap StartTime="{activity.start.isoformat()}"><Track>{points}</Track></Lap>'
        "</Activity></Activities></TrainingCenterDatabase>"
    )
    library.submit(data.encode(), f"{name}.tcx")
    Worker(library).drain()


def test_library_predictions_zones_settings_and_exclusions(library):
    empty = library.pace.predictions(date(2026, 1, 10))
    assert empty["threshold"] is None and empty["zones"] == [] and empty["activity_count"] == 0

    store_run(library, run(), "steady")
    store_run(library, run(speed=3.5, start=START + timedelta(days=200)), "later")
    result = library.pace.predictions(date(2026, 1, 10))
    assert result["activity_count"] == 1 and result["pending_activity_count"] == 0
    assert result["predictions"][0]["seconds"] == pytest.approx(5000 / 3, rel=0.01)
    assert result["threshold"]["method"] == "estimated" and len(result["zones"]) == 6
    # A run only counts inside the window, and never for an earlier day.
    assert library.pace.predictions(date(2025, 12, 1))["activity_count"] == 0
    assert library.pace.predictions(date(2026, 4, 30))["activity_count"] == 0

    id_ = result["predictions"][0]["source"]["activity_id"]
    zones = library.pace.activity_result(id_)["result"]
    assert zones["threshold"]["method"] == "estimated"
    assert sum(z["seconds"] for z in zones["zones"]) == pytest.approx(2000, rel=0.01)

    entered = ThresholdPace(effective_from=date(2026, 1, 1), threshold_s_per_km=300)
    assert library.pace.set_threshold(entered) == {"revision": 1, "changed": True}
    assert library.pace.set_threshold(entered) == {"revision": 1, "changed": False}
    assert library.pace.activity_result(id_)["result"]["threshold"]["method"] == "entered"
    with pytest.raises(ConflictError):
        library.pace.update_settings(PaceSettingsInput(expected_revision=0, plan=PacePlan()))
    off = PaceSettingsInput(expected_revision=1, plan=PacePlan(use_estimate=False))
    library.pace.update_settings(off)
    without = library.pace.activity_result(id_)["result"]
    assert without["zones"] == [] and "missing_threshold_pace" in without["warnings"]

    with library.db.connect() as c:
        best = c.execute(
            "SELECT id FROM best_efforts WHERE activity_id=? AND kind='distance'", (id_,)
        ).fetchone()[0]
    library.set_excluded("record", best, True)
    excluded = library.pace.predictions(date(2026, 1, 10))
    assert excluded["activity_count"] == 0 and excluded["excluded_activity_count"] == 1
    assert excluded["predictions"][0]["seconds"] is None


def test_changing_the_sport_updates_pace(library):
    library.submit(fit_bytes(), "ride.fit")
    worker = Worker(library)
    worker.drain()
    id_ = library.list_activities()[0]["id"]
    assert library.pace.activity_result(id_)["state"] == "not_applicable"
    library.update_metadata(id_, MetadataPatch(expected_revision=0, sport="running"))
    assert library.pace.activity_result(id_)["state"] == "pending"
    worker.drain()
    assert library.pace.activity_result(id_)["state"] == "ready"
    library.update_metadata(id_, MetadataPatch(expected_revision=1, sport="cycling"))
    assert library.pace.activity_result(id_)["state"] == "not_applicable"
    with pytest.raises(KeyError):
        library.pace.activity_result("missing")


def test_pace_api(library):
    store_run(library, run(), "steady")
    client = TestClient(create_app(library.settings), headers={"X-Skrita-Client": "local"})
    assert "pace_analysis" in client.get("/api/capabilities").json()["features"]
    body = client.get("/api/pace/predictions?as_of=2026-01-10&tz=UTC").json()
    assert body["predictions"][0]["source"]["date"] == "2026-01-01"
    id_ = body["predictions"][0]["source"]["activity_id"]
    assert client.get(f"/api/activities/{id_}/pace").json()["state"] == "ready"
    assert client.get("/api/activities/none/pace").status_code == 404
    assert client.get("/api/pace/predictions?tz=Nowhere/City").status_code == 422
    assert client.get("/api/pace/predictions?days=3").status_code == 422
    settings = client.get("/api/pace/settings").json()
    update = {"expected_revision": settings["revision"], "plan": settings["plan"]}
    assert client.put("/api/pace/settings", json=update).json()["changed"] is False
    update["expected_revision"] = 9
    assert client.put("/api/pace/settings", json=update).status_code == 409
