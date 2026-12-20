import json

import httpx
import pytest
from conftest import gpx_bytes, track
from fastapi.testclient import TestClient
from test_providers import FakeGarmin, _jwt, _zip

from skrita.api import create_app
from skrita.cli import execute, parser
from skrita.garmin_changes import GARMIN_TYPES, SKRITA_FAMILIES, edit_differs, sport_change
from skrita.providers.garmin import LIST_PATH, GarminRetryableError
from skrita.worker import Worker

HEADERS = {"X-Skrita-Client": "local"}


class Account(FakeGarmin):
    """Each activity gets its own recording, a type, a distance and a duration."""

    def __init__(self, count=20):
        super().__init__(count)
        for item in self.items:
            item.update(
                activityType={"typeKey": "cycling"}, distance=20000.0, duration=3600.0, name="Ride"
            )
        self.fail_list_from_call = None

    def handler(self, request):
        if request.url.path.endswith("/token"):
            return httpx.Response(200, text=_jwt(), headers={"content-type": "text/plain"})
        if request.url.path == LIST_PATH:
            if self.fail_list_from_call and self.list_calls + 1 >= self.fail_list_from_call:
                self.list_calls += 1
                return httpx.Response(429, headers={"Retry-After": "120"})
            return super().handler(request)
        if request.url.path.rsplit("/", 1)[-1].isdigit():
            number = int(request.url.path.rsplit("/", 1)[1])
            body = gpx_bytes(track(shift_s=number * 86400))
            return httpx.Response(200, content=_zip(f"{number}_UNKNOWN.gpx", body))
        return super().handler(request)

    def item(self, activity_id):
        return next(i for i in self.items if i["activityId"] == activity_id)


def imported(library, count=20, **kwargs):
    fake = Account(count)
    sync = fake.sync(library, changes_pause_s=0, sleep=lambda s: None, **kwargs)
    sync.connect()
    sync.run()
    Worker(library).drain()
    return fake, sync


def open_kinds(sync):
    return sorted((c["external_id"], c["kind"]) for c in sync.changes.open_changes())


# --- deleted -----------------------------------------------------------------


def test_deleted_activity_is_flagged_once_and_clears_itself(library):
    fake, sync = imported(library)
    gone = fake.item(1003)
    fake.items.remove(gone)
    result = sync.check_changes()
    assert result["complete"] and result["deleted"]["flagged"] == 1
    sync.check_changes()  # no duplicate
    assert open_kinds(sync) == [("1003", "deleted")]
    assert sync.status()["open_changes"] == 1
    fake.items.append(gone)  # Garmin lists it again
    sync.check_changes()
    assert open_kinds(sync) == []
    with library.db.connect() as c:
        row = c.execute("SELECT resolution FROM provider_changes").fetchone()
    assert row["resolution"] == "cleared"


@pytest.mark.parametrize("gone", [6, 20])
def test_deleted_guard_skips_a_suspicious_listing(library, gone):
    fake, sync = imported(library)
    if gone == 20:
        fake.items.clear()
    else:
        del fake.items[:gone]  # more than max(5, 5%) missing
    result = sync.check_changes()
    assert result["deleted"]["skipped"] == ("empty_listing" if gone == 20 else "too_many_missing")
    assert open_kinds(sync) == []


def test_deleted_guard_allows_five_missing(library):
    fake, sync = imported(library)
    del fake.items[:5]
    assert sync.check_changes()["deleted"]["flagged"] == 5


def test_deletion_is_not_judged_after_an_interrupted_listing(library):
    fake, sync = imported(library, count=120)
    del fake.items[:2]
    fake.fail_list_from_call = fake.list_calls + 2  # second page is rate limited
    with pytest.raises(GarminRetryableError):
        sync.check_changes()
    assert open_kinds(sync) == []
    with library.db.connect() as c:
        assert c.execute("SELECT last_change_listing FROM sync_state").fetchone()[0] is None


def test_stop_request_ends_listing_without_judging_deletions(library):
    fake, sync = imported(library, count=120)
    del fake.items[:2]
    sync._requested = True
    assert sync.check_changes()["complete"] is False
    assert open_kinds(sync) == []


def test_accepting_a_deletion_is_the_reversible_tombstone(library):
    fake, sync = imported(library)
    fake.items.remove(fake.item(1001))
    sync.check_changes()
    with library.db.connect() as c:
        originals = c.execute("SELECT count(*) FROM imports").fetchone()[0]
    sync.changes.resolve("1001", "deleted", "accept")
    assert open_kinds(sync) == []
    assert len(library.list_activities()) == 19
    with library.db.connect() as c:
        assert c.execute("SELECT count(*) FROM imports").fetchone()[0] == originals
        assert (
            c.execute("SELECT count(*) FROM activities WHERE deleted_at IS NOT NULL").fetchone()[0]
            == 1
        )
    sync.check_changes()  # tombstoned, so not reported again
    assert open_kinds(sync) == []


# --- sport -------------------------------------------------------------------


@pytest.mark.parametrize(
    "ours,theirs,flagged",
    [
        ("cycling", "motorcycling", True),
        ("cycling", "motorcycling_v2", True),
        ("cycling", "mountain_biking", False),
        ("cycling", "e_bike_mountain", False),
        ("indoor_cycling", "cycling", False),
        ("running", "trail_running", False),
        ("running", "treadmill_running", False),
        ("running", "cross_country_skiing", True),
        ("running", "hiking", True),
        ("alpine_skiing", "backcountry_skiing", False),
        ("alpine_skiing", "resort_skiing_snowboarding_ws", False),
        ("alpine_skiing", "hiking", True),
        ("alpine_skiing", "cross_country_skiing_ws", True),
        ("cross_country_skiing", "skate_skiing_ws", False),
        ("walking", "hiking", False),
        ("cycling", "multi_sport", False),
        ("cycling", "other", False),
        ("cycling", "transition", False),
        ("cycling", "strength_training", False),
        ("other", "running", False),
        (None, "running", False),
    ],
)
def test_sport_families(ours, theirs, flagged):
    detail = sport_change(ours, {"activityType": {"typeKey": theirs}})
    assert bool(detail) is flagged


def test_sport_families_only_suggest_valid_sports():
    from skrita.metadata import SPORTS

    assert {s for _, s in GARMIN_TYPES.values() if s} <= set(SPORTS)
    assert set(SKRITA_FAMILIES) <= set(SPORTS)


def test_sport_change_is_flagged_and_accept_uses_garmins_sport(library):
    fake, sync = imported(library)
    fake.item(1019)["activityType"] = {"typeKey": "hiking"}
    fake.item(1018)["activityType"] = {"typeKey": "motorcycling"}
    sync.run()  # a normal pass lists the newest page, so no full listing is needed
    changes = {c["external_id"]: c for c in sync.changes.open_changes()}
    assert changes["1019"]["detail"] == {
        "skrita_sport": "cycling",
        "garmin_type": "hiking",
        "suggested_sport": "hiking",
    }
    assert changes["1018"]["detail"]["suggested_sport"] is None
    with pytest.raises(ValueError, match="no matching sport"):
        sync.changes.resolve("1018", "sport", "accept")
    sync.changes.resolve("1019", "sport", "accept")
    activity_id = changes["1019"]["activity"]["id"]
    assert library.metadata(activity_id)["effective"]["sport"] == "hiking"
    assert open_kinds(sync) == [("1018", "sport")]


def test_sport_change_clears_when_garmin_agrees_again(library):
    fake, sync = imported(library)
    fake.item(1019)["activityType"] = {"typeKey": "hiking"}
    sync.run()
    assert open_kinds(sync) == [("1019", "sport")]
    fake.item(1019)["activityType"] = {"typeKey": "road_biking"}
    sync.run()
    assert open_kinds(sync) == []


def test_ignored_sport_change_stays_ignored(library):
    fake, sync = imported(library)
    fake.item(1019)["activityType"] = {"typeKey": "hiking"}
    sync.run()
    sync.changes.resolve("1019", "sport", "ignore")
    sync.run()
    sync.check_changes()
    assert open_kinds(sync) == []
    fake.item(1019)["activityType"] = {"typeKey": "motorcycling"}  # its detail changed
    sync.run()
    assert open_kinds(sync) == [("1019", "sport")]


# --- edited ------------------------------------------------------------------


@pytest.mark.parametrize(
    "change,flagged",
    [
        ({"distance": 20300.0}, True),
        ({"distance": 20005.0}, False),
        ({"duration": 3500.0}, True),
        ({"duration": 3603.0}, False),
        ({"beginTimestamp": 60_000}, True),
        ({"beginTimestamp": 500}, False),
        ({"name": "Renamed"}, False),
    ],
)
def test_edit_detection(library, change, flagged):
    fake, sync = imported(library, count=2)
    item = fake.item(1001)
    if "beginTimestamp" in change:
        change = {"beginTimestamp": item["beginTimestamp"] + change["beginTimestamp"]}
    item.update(change)
    sync.run()
    assert open_kinds(sync) == ([("1001", "edited")] if flagged else [])


def test_edit_keeps_original_values_and_clears_when_reverted(library):
    fake, sync = imported(library, count=2)
    item = fake.item(1001)
    item["distance"] = 19000.0
    sync.run()
    item["distance"] = 18000.0
    sync.run()
    (change,) = sync.changes.open_changes()
    assert change["detail"]["before"]["distance_m"] == 20000.0
    assert change["detail"]["after"]["distance_m"] == 18000.0
    item["distance"] = 20000.0
    sync.run()
    assert open_kinds(sync) == []


def test_edit_accept_only_acknowledges_and_ignore_persists(library):
    fake, sync = imported(library, count=2)
    activity = library.list_activities()[0]
    before = library.metadata(activity["id"])
    fake.item(1001)["duration"] = 3000.0
    sync.run()
    sync.changes.resolve("1001", "edited", "accept")
    assert open_kinds(sync) == []
    assert library.metadata(activity["id"]) == before
    sync.run()
    assert open_kinds(sync) == []
    fake.item(1001)["duration"] = 2000.0  # a new edit is a new report
    sync.run()
    sync.changes.resolve("1001", "edited", "ignore")
    sync.run()
    sync.check_changes()
    assert open_kinds(sync) == []
    fake.item(1001)["distance"] = 15000.0
    sync.run()
    assert open_kinds(sync) == [("1001", "edited")]


def test_edit_differs_ignores_missing_values():
    empty = {"start_ms": None, "distance_m": None, "duration_s": None}
    assert not edit_differs(empty, {"start_ms": 1, "distance_m": 5.0, "duration_s": 9.0})


# --- schedule ----------------------------------------------------------------


def test_complete_listing_runs_weekly_after_the_import_and_pauses_between_pages(library):
    now = [1_000_000.0]
    pauses = []
    fake = Account(120)
    sync = fake.sync(library, clock=lambda: now[0], changes_pause_s=2.0, sleep=pauses.append)
    sync.connect()
    assert sync.maybe_run() is not None
    assert fake.list_calls == 4  # the import's two pages, then the complete listing's two
    assert pauses == [2.0]  # one pause between its pages
    for days, calls, pause_count in ((0.2, 5, 1), (6, 6, 1), (8, 9, 2)):
        now[0] = 1_000_000.0 + days * 24 * 3600
        sync.request()
        sync.maybe_run()
        assert (fake.list_calls, len(pauses)) == (calls, pause_count)


def test_failed_listing_never_fails_the_activity_sync(library):
    now = [1_000_000.0]
    fake = Account(120)
    sync = fake.sync(library, clock=lambda: now[0], changes_pause_s=0, sleep=lambda s: None)
    sync.connect()
    sync.run()
    fake.fail_list_from_call = fake.list_calls + 2
    with library.db.connect() as c:
        c.execute("UPDATE sync_state SET last_change_listing=NULL")
    assert sync.maybe_run() is not None  # the sync itself succeeded
    assert sync.status()["last_error"] is None
    assert sync._next_changes >= now[0] + 120
    assert open_kinds(sync) == []


# --- API and CLI ---------------------------------------------------------------


def test_api_lists_and_decides_changes(library):
    fake, sync = imported(library)
    fake.items.remove(fake.item(1005))
    fake.item(1002)["activityType"] = {"typeKey": "hiking"}
    sync.check_changes()
    client = TestClient(create_app(library.settings, sync))
    assert "garmin_changes" in client.get("/api/capabilities").json()["features"]
    changes = client.get("/api/garmin/changes").json()
    assert {(c["external_id"], c["kind"]) for c in changes} == {
        ("1002", "sport"),
        ("1005", "deleted"),
    }
    assert client.get("/api/status").json()["garmin"]["open_changes"] == 2
    url = "/api/garmin/changes/1005/deleted"
    assert client.post(url, json={"action": "ignore"}).status_code == 403  # write guard
    assert client.post(url, json={"action": "explode"}, headers=HEADERS).status_code == 422
    assert (
        client.post(
            "/api/garmin/changes/1005/bogus", json={"action": "ignore"}, headers=HEADERS
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/garmin/changes/9999/deleted", json={"action": "ignore"}, headers=HEADERS
        ).status_code
        == 404
    )
    assert client.post(url, json={"action": "accept"}, headers=HEADERS).status_code == 200
    assert client.post(url, json={"action": "accept"}, headers=HEADERS).status_code == 409
    done = client.post("/api/garmin/changes/1002/sport", json={"action": "accept"}, headers=HEADERS)
    assert done.json()["sport"] == "hiking"
    assert client.get("/api/garmin/changes").json() == []
    assert client.get("/api/status").json()["garmin"]["open_changes"] == 0


def test_api_status_counts_without_a_garmin_connection(library):
    client = TestClient(create_app(library.settings))
    assert client.get("/api/status").json()["garmin"]["open_changes"] == 0
    assert client.get("/api/garmin/changes").json() == []


def test_cli_lists_accepts_and_ignores(library):
    fake, sync = imported(library)
    fake.items.remove(fake.item(1005))
    fake.item(1002)["activityType"] = {"typeKey": "hiking"}
    sync.check_changes()

    def run(*args):
        return execute(parser().parse_args(["--data-dir", str(library.settings.data_dir), *args]))

    listed = run("garmin", "changes")["open_changes"]
    assert {(c["external_id"], c["kind"]) for c in listed} == {
        ("1002", "sport"),
        ("1005", "deleted"),
    }
    assert listed[0]["activity"]["name"] and listed[0]["activity"]["start"]
    with pytest.raises(ValueError, match="--kind"):
        run("garmin", "changes", "--accept", "1005")
    assert run("garmin", "changes", "--ignore", "1002", "--kind", "sport")["action"] == "ignore"
    assert run("garmin", "changes", "--accept", "1005", "--kind", "deleted")["removed"] == 1
    assert run("garmin", "changes")["open_changes"] == []
    json.dumps(run("garmin", "changes"))
