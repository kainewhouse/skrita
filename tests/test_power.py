import random
from datetime import UTC, date, datetime, timedelta

import pytest
from conftest import gpx_bytes, track
from fastapi.testclient import TestClient

import skrita.power_store as power_store
from skrita.analysis import power_efforts
from skrita.api import create_app
from skrita.backup import backup_library, restore_library
from skrita.config import Settings
from skrita.library import Library
from skrita.metadata import ConflictError, MetadataPatch
from skrita.models import TimerInterval
from skrita.power import (
    FtpProfile,
    PowerPlan,
    PowerSettingsInput,
    apply_ftp,
    measure_power,
)
from skrita.worker import Worker

JAN = date(2026, 1, 1)


def ride(values, step_s=1, sport="cycling", shift_s=0):
    """Each value is held from its sample until the next one."""
    activity = track(
        coords=[(i * 5, 0) for i in range(len(values) + 1)],
        step_s=step_s,
        sport=sport,
        shift_s=shift_s,
    )
    for sample, value in zip(activity.samples, [*values, None], strict=True):
        sample.power_w = value
    return activity


def ftp_plan(ftp=200, group="cycling", day=JAN, **changes):
    return PowerPlan(profiles=[FtpProfile(effective_from=day, group=group, ftp_w=ftp)], **changes)


def curve(activity):
    return {p.duration_s: p for p in measure_power(activity).curve}


def submit(library, activity, name):
    library.submit(gpx_bytes(activity), name)
    Worker(library).drain()


def ids(library):
    return [a["id"] for a in reversed(library.list_activities())]


def test_constant_power_is_exact_for_every_statistic():
    result = measure_power(ride([200] * 3600))
    assert [p.duration_s for p in result.curve][-1] == 3600
    assert all(p.power_w == pytest.approx(200) for p in result.curve)
    assert result.weighted_power_w == pytest.approx(200)
    assert result.work_j == pytest.approx(720_000)
    assert (result.coverage, result.valid_power_seconds) == (1, 3600)
    assert result.warnings == []
    derived = apply_ftp(result, "cycling", JAN, ftp_plan(200))
    assert derived["intensity"] == pytest.approx(1)
    assert derived["load"] == pytest.approx(100)  # one hour at FTP
    assert derived["variability_index"] == pytest.approx(1)


def test_curve_and_weighted_power_match_brute_force():
    rng = random.Random(7)
    values = [rng.choice((0, 0, 90, 150, 220, 400, 900)) for _ in range(400)]
    found = curve(ride(values))
    for duration, point in found.items():
        windows = [
            sum(values[i : i + duration]) / duration for i in range(len(values) - duration + 1)
        ]
        assert point.power_w == pytest.approx(max(windows), abs=1e-3)
        offset = (point.start - datetime(2026, 1, 1, 12, tzinfo=UTC)).total_seconds()
        assert offset == pytest.approx(windows.index(max(windows)), abs=1e-3)
    assert max(found) == 360
    rolling = [sum(values[i : i + 30]) / 30 for i in range(len(values) - 29)]
    expected = (sum(v**4 for v in rolling) / len(rolling)) ** 0.25
    assert measure_power(ride(values)).weighted_power_w == pytest.approx(expected)


def test_curve_agrees_with_stored_power_records_on_irregular_sampling():
    activity = ride([100, 300, 250, 600, 50, 0, 220] * 60, step_s=3.7)
    found = curve(activity)
    records = {int(e.target): e.value for e in power_efforts(activity)}
    assert set(records) == {5, 30, 60, 300, 1200}
    for target, value in records.items():
        assert found[target].power_w == pytest.approx(value, abs=1e-3)


def test_zeros_count_but_missing_samples_gaps_and_pauses_break_windows():
    coasting = measure_power(ride([300] * 30 + [0] * 30 + [300] * 30))
    assert coasting.zero_power_seconds == 30
    assert coasting.average_power_w == pytest.approx(200)
    assert max(p.duration_s for p in coasting.curve) == 90

    missing = measure_power(ride([300] * 30 + [None] * 30 + [300] * 30))
    assert max(p.duration_s for p in missing.curve) == 30
    assert missing.average_power_w == 300  # missing is not zero
    assert missing.coverage == pytest.approx(2 / 3)
    assert "partial_power_coverage" in missing.warnings

    paused = ride([300] * 90)
    start = paused.start
    paused.timer_intervals = [
        TimerInterval(start=start, end=start + timedelta(seconds=30)),
        TimerInterval(start=start + timedelta(seconds=60), end=paused.end),
    ]
    result = measure_power(paused)
    assert max(p.duration_s for p in result.curve) == 30
    assert (result.denominator_seconds, result.coverage) == (60, 1)

    broken = ride([300] * 60)
    for sample in broken.samples[30:]:
        sample.part = 1
    assert max(p.duration_s for p in measure_power(broken).curve) == 30


def test_zone_bounds_belong_to_the_higher_zone_and_cover_all_exposure():
    plan = ftp_plan(200)
    values = [0, 109, 110, 150, 180, 210, 240, 300, 900]
    result = measure_power(ride(values))
    zones = apply_ftp(result, "cycling", JAN, plan)["zones"]
    assert [z["seconds"] for z in zones] == [2, 1, 1, 1, 1, 1, 2]
    assert sum(z["seconds"] for z in zones) == result.valid_power_seconds
    assert zones[0]["lower_w"] == 0 and zones[-1]["upper_w"] is None


def test_ftp_is_dated_and_never_crosses_sport_groups():
    plan = PowerPlan(
        profiles=[
            FtpProfile(effective_from=date(2026, 2, 1), ftp_w=250),
            FtpProfile(effective_from=JAN, ftp_w=200),
            FtpProfile(effective_from=JAN, group="running", ftp_w=320),
        ]
    )
    assert plan.profile_for("cycling", date(2025, 12, 31)) is None
    assert plan.profile_for("indoor_cycling", date(2026, 1, 31)).ftp_w == 200
    assert plan.profile_for("cycling", date(2026, 2, 1)).ftp_w == 250
    assert plan.profile_for("running", date(2026, 3, 1)).ftp_w == 320
    assert plan.profile_for("rowing", JAN) is None
    run = measure_power(ride([250] * 60, sport="running"))
    derived = apply_ftp(run, "running", JAN, ftp_plan(200))
    assert derived["intensity"] is None and derived["zones"] == []
    assert derived["warnings"] == ["missing_ftp_profile"]
    assert apply_ftp(run, "rowing", JAN, plan)["warnings"] == ["no_power_zones_for_sport"]


def test_load_is_withheld_for_low_coverage_and_unlocated_pauses():
    low = measure_power(ride([200] * 40 + [None] * 60))
    derived = apply_ftp(low, "cycling", JAN, ftp_plan())
    assert derived["load"] is None
    assert "insufficient_power_coverage" in derived["warnings"]
    partial = measure_power(ride([200] * 60 + [None] * 40))
    # Only the measured minute counts; nothing is scaled up.
    assert apply_ftp(partial, "cycling", JAN, ftp_plan())["load"] == pytest.approx(100 / 60)
    activity = ride([200] * 100)
    activity.source_summary["timer_s"] = 50
    unlocated = measure_power(activity)
    assert "unlocated_timer_pauses" in unlocated.warnings
    assert apply_ftp(unlocated, "cycling", JAN, ftp_plan())["load"] is None


def test_no_power_short_and_invalid_recordings_are_unknown_not_zero():
    none = measure_power(ride([None] * 60))
    assert none.warnings == ["no_power_data"] and none.average_power_w is None
    short = measure_power(ride([200] * 20))
    assert short.weighted_power_w is None and short.average_power_w == 200
    backwards = ride([200] * 60)
    backwards.samples[10].time = backwards.samples[5].time
    assert measure_power(backwards).warnings == ["invalid_sample_timestamps"]
    assert "implausible_power" in measure_power(ride([200] * 40 + [60000])).warnings


@pytest.mark.parametrize(
    "plan",
    [
        {"zone_lower_bounds": [0.1, 0.55, 0.75, 0.9, 1.05, 1.2, 1.5]},
        {"zone_lower_bounds": [0, 0.75, 0.55, 0.9, 1.05, 1.2, 1.5]},
        {"profiles": [{"effective_from": "2026-01-01", "ftp_w": 0}]},
        {"profiles": [{"effective_from": "2026-01-01", "ftp_w": 200}] * 2},
        {"profiles": [{"effective_from": "2026-01-01", "ftp_w": 200, "group": "rowing"}]},
    ],
)
def test_invalid_settings_are_rejected(plan):
    with pytest.raises(ValueError):
        PowerPlan(**plan)


def test_settings_are_revisioned_and_need_no_reprocessing(library):
    submit(library, ride([200] * 1300), "ride.gpx")
    (id_,) = ids(library)
    before = library.power.activity_result(id_)
    assert before["result"]["ftp_w"] is None
    assert "missing_ftp_profile" in before["result"]["warnings"]
    assert library.power.set_ftp(FtpProfile(effective_from=JAN, ftp_w=250))["revision"] == 1
    assert Worker(library).drain() == 0
    result = library.power.activity_result(id_)["result"]
    assert result["intensity"] == pytest.approx(0.8)
    assert result["load"] == pytest.approx(1300 / 3600 * 64)
    # The same date is replaced, an identical save is a no-op, and history remains.
    library.power.set_ftp(FtpProfile(effective_from=JAN, ftp_w=200))
    assert library.power.set_ftp(FtpProfile(effective_from=JAN, ftp_w=200))["changed"] is False
    assert [len(h["plan"]["profiles"]) for h in library.power.history()] == [0, 1, 1]
    with pytest.raises(ConflictError):
        library.power.update_settings(PowerSettingsInput(expected_revision=0, plan=PowerPlan()))


def test_library_curve_ranges_exclusions_and_sport_separation(library):
    submit(library, ride([200] * 1300), "a.gpx")
    submit(library, ride([300] * 600, shift_s=86400 * 40), "b.gpx")
    submit(library, ride([400] * 1300, sport="running", shift_s=86400), "c.gpx")
    submit(library, ride([None] * 60, shift_s=86400 * 2), "d.gpx")
    first, run, _, second = ids(library)
    full = library.power.curve()
    assert full["sport"] == "cycling"
    assert full["sports"] == [{"sport": "cycling", "count": 2}, {"sport": "running", "count": 1}]
    points = {p["duration_s"]: p for p in full["points"]}
    assert (points[600]["power_w"], points[600]["activity_id"]) == (300, second)
    assert (points[1200]["power_w"], points[1200]["activity_id"]) == (200, first)
    submit(library, ride([300] * 600, shift_s=86400 * 50), "later-tie.gpx")
    tied = {p["duration_s"]: p for p in library.power.curve()["points"]}
    assert tied[600]["activity_id"] == second  # the earliest equal effort is kept
    library.delete_activity(ids(library)[-1])
    january = library.power.curve(start=JAN, end=date(2026, 1, 31))
    assert {p["activity_id"] for p in january["points"]} == {first}
    assert library.power.curve("running")["points"][0]["activity_id"] == run
    assert library.power.curve("rowing")["points"] == []
    with pytest.raises(ValueError):
        library.power.curve(start=date(2026, 2, 1), end=JAN)

    record = next(
        r for r in library.records("cycling") if r["kind"] == "power" and r["target"] == 300
    )
    assert record["activity_id"] == second
    library.set_excluded("record", record["id"], True)
    reviewed = library.power.curve()
    assert reviewed["excluded_activity_count"] == 1
    assert {p["activity_id"] for p in reviewed["points"]} == {first}
    library.set_excluded("record", record["id"], False)
    library.delete_activity(second)
    assert {p["activity_id"] for p in library.power.curve()["points"]} == {first}


def test_ftp_history_keeps_estimates_apart_from_configured_values(library):
    submit(library, ride([200] * 1300), "a.gpx")
    submit(library, ride([240] * 1300, shift_s=86400), "b.gpx")
    submit(library, ride([260] * 1300, shift_s=86400 * 40), "c.gpx")
    submit(library, ride([500] * 600, shift_s=86400 * 41), "too-short.gpx")
    history = library.power.ftp_history()
    assert history["configured"] == []
    assert [(e["month"], e["estimated_ftp_w"]) for e in history["estimates"]] == [
        ("2026-01", pytest.approx(228)),
        ("2026-02", pytest.approx(247)),
    ]
    # An estimate never becomes an input.
    assert library.power.activity_result(ids(library)[0])["result"]["ftp_w"] is None
    library.power.set_ftp(FtpProfile(effective_from=JAN, group="running", ftp_w=300))
    assert library.power.ftp_history("cycling")["configured"] == []
    assert library.power.ftp_history("running")["configured"] == [
        {"effective_from": "2026-01-01", "ftp_w": 300}
    ]


def test_measurement_survives_metadata_edits_and_follows_sport(library):
    submit(library, ride([200] * 1300), "a.gpx")
    (id_,) = ids(library)
    library.power.set_ftp(FtpProfile(effective_from=JAN, ftp_w=200))
    library.update_metadata(id_, MetadataPatch(expected_revision=0, sport="running"))
    with library.db.connect() as c:
        assert not c.execute("SELECT 1 FROM jobs WHERE kind='power' AND status='queued'").fetchone()
    assert library.power.activity_result(id_)["result"]["intensity"] is None
    Worker(library).drain()
    library.rebuild()
    with library.db.connect() as c:
        assert c.execute("SELECT 1 FROM jobs WHERE kind='power' AND status='queued'").fetchone()


def test_stale_results_are_hidden_and_requeued(library, monkeypatch):
    submit(library, ride([200] * 1300), "a.gpx")
    (id_,) = ids(library)
    monkeypatch.setattr(power_store, "POWER_VERSION", "9.9.9")
    assert library.power.activity_result(id_)["state"] == "pending"
    assert library.power.curve()["pending_activity_count"] == 1
    assert library.power.curve()["points"] == []
    Library(library.settings)
    Library(library.settings)  # repeated starts queue once
    with library.db.connect() as c:
        queued = c.execute(
            "SELECT count(*) FROM jobs WHERE kind='power' AND status='queued'"
        ).fetchone()[0]
    assert queued == 1


def test_backup_restores_settings_and_results(library, tmp_path):
    submit(library, ride([200] * 1300), "a.gpx")
    library.power.set_ftp(FtpProfile(effective_from=JAN, ftp_w=200))
    backup_library(library, tmp_path / "backup")
    restore_library(tmp_path / "backup", tmp_path / "restored")
    restored = Library(Settings(tmp_path / "restored"))
    assert restored.power.settings() == library.power.settings()
    assert restored.power.curve() == library.power.curve()


def test_power_api_contract(tmp_path):
    app = create_app(Settings(tmp_path / "library"))
    library = app.state.library
    submit(library, ride([200] * 1300), "a.gpx")
    (id_,) = ids(library)
    headers = {"X-Skrita-Client": "local"}
    with TestClient(app, base_url="http://127.0.0.1") as client:
        assert "power_analysis" in client.get("/api/capabilities").json()["features"]
        body = {"expected_revision": 0, "plan": ftp_plan().model_dump(mode="json")}
        assert client.put("/api/power/settings", json=body).status_code == 403
        saved = client.put("/api/power/settings", json=body, headers=headers)
        assert saved.json() == {"revision": 1, "changed": True}
        assert client.put("/api/power/settings", json=body, headers=headers).status_code == 409
        assert len(client.get("/api/power/settings/history").json()) == 2
        result = client.get(f"/api/activities/{id_}/power").json()
        assert result["state"] == "ready" and result["result"]["load"] is not None
        assert "power_seconds" not in result["result"]
        assert client.get("/api/activities/missing/power").status_code == 404
        assert client.get("/api/power/curve?tz=Nowhere/Nope").status_code == 422
        assert client.get("/api/power/curve?start=2026-02-01&end=2026-01-01").status_code == 422
        assert client.get("/api/power/curve?start=2026-01-01").json()["points"]
        assert client.get("/api/power/ftp").json()["configured"][0]["ftp_w"] == 200
        library.delete_activity(id_)
        assert client.get(f"/api/activities/{id_}/power").status_code == 404
