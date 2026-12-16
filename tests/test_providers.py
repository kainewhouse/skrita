import base64
import io
import json
import time
import zipfile
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from conftest import fit_bytes, gpx_bytes, track

from skrita.providers.base import Page, RemoteActivity, sync_page
from skrita.providers.garmin import (
    DAILY_PATH,
    LIST_PATH,
    GarminAuthError,
    GarminNotConfigured,
    GarminRetryableError,
    PersonalTokenClient,
)
from skrita.sync import GarminSync
from skrita.worker import Worker


def test_sync_failure_replay_and_checkpoint(library):
    class FixtureProvider:
        name, account = "fixture", "test"
        fail = True

        def discover(self, cursor):
            assert cursor is None
            return Page(
                (RemoteActivity("1", "one.gpx"), RemoteActivity("2", "two.gpx")), "checkpoint"
            )

        def download(self, activity):
            if activity.external_id == "2" and self.fail:
                raise OSError("offline")
            return gpx_bytes(track(shift_s=int(activity.external_id) * 86400))

    provider = FixtureProvider()
    with pytest.raises(OSError):
        sync_page(library, provider)
    with library.db.connect() as c:
        assert c.execute("SELECT cursor FROM sync_state").fetchone()[0] is None
        assert c.execute("SELECT count(*) FROM imports").fetchone()[0] == 1
    provider.fail = False
    sync_page(library, provider)
    Worker(library).drain()
    assert len(library.list_activities()) == 2
    with library.db.connect() as c:
        assert c.execute("SELECT cursor FROM sync_state").fetchone()[0] == "checkpoint"


def test_token_cache_refresh_and_redaction():
    calls = []

    def handler(request):
        assert request.headers["Authorization"] == "ApiKey fake-test-secret"
        calls.append(1)
        return httpx.Response(200, json={"access_token": "test-token", "expires_in": 86400})

    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        client = PersonalTokenClient(lambda: "fake-test-secret", http)
        assert client.token() == client.token() == "test-token"
        assert len(calls) == 1
        client.invalidate()
        assert client.token() == "test-token"
        assert len(calls) == 2


@pytest.mark.parametrize(
    "status,error",
    [
        (401, GarminAuthError),
        (403, GarminAuthError),
        (429, GarminRetryableError),
        (503, GarminRetryableError),
        (302, GarminAuthError),
    ],
)
def test_auth_failure_classes_do_not_leak_bodies(status, error):
    with httpx.Client(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(
                status, headers={"Retry-After": "120"}, text="private service body"
            )
        )
    ) as http:
        client = PersonalTokenClient(lambda: "fake-test-secret", http)
        with pytest.raises(error) as caught:
            client.token()
        assert "private" not in str(caught.value)
        assert "secret" not in str(caught.value)
        if isinstance(caught.value, GarminRetryableError):
            assert caught.value.retry_after_seconds == 120


def _jwt(lifetime_s=86400):
    claims = base64.urlsafe_b64encode(
        json.dumps({"exp": int(time.time()) + lifetime_s}).encode()
    ).decode()
    return f"eyJhbGciOiJub25lIn0.{claims.rstrip('=')}.signature"


def _zip(name, data):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(name, data)
    return buffer.getvalue()


class FakeGarmin:
    """In-memory Personal API: newest-first list, ZIP downloads, plain-text JWT."""

    def __init__(self, count=5):
        start = datetime(2026, 12, 1, tzinfo=UTC)
        self.items = [
            {
                "activityId": 1000 + i,
                "beginTimestamp": int((start + timedelta(days=i)).timestamp() * 1000),
            }
            for i in range(count)
        ]
        self.broken: set[int] = set()
        self.tcx: dict[int, bytes] = {}
        self.token_status = 200
        self.downloads: list[int] = []
        self.list_calls = 0
        self.daily_requests: list[tuple[str, str]] = []
        self.daily_status = 200

    def handler(self, request):
        if request.url.path.endswith("/token"):
            assert request.headers["Authorization"] == "ApiKey fake-test-secret"
            if self.token_status != 200:
                return httpx.Response(self.token_status)
            return httpx.Response(200, text=_jwt(), headers={"content-type": "text/plain"})
        assert request.headers["Authorization"].startswith("Bearer eyJ")
        if request.url.path == LIST_PATH:
            self.list_calls += 1
            start = int(request.url.params["start"])
            limit = int(request.url.params["limit"])
            newest_first = sorted(self.items, key=lambda i: -i["beginTimestamp"])
            return httpx.Response(200, json=newest_first[start : start + limit])
        if request.url.path == DAILY_PATH:
            first, last = request.url.params["startDate"], request.url.params["endDate"]
            self.daily_requests.append((first, last))
            days = [{"calendarDate": last, "heartRate": {"restingValue": 58, "maxValue": 150}}]
            if first != last:
                days.append({"calendarDate": first, "heartRate": {"minValue": 50}})
            return httpx.Response(self.daily_status, json={"data": days})
        activity_id = int(request.url.path.rsplit("/", 1)[1])
        self.downloads.append(activity_id)
        if activity_id in self.broken:
            return httpx.Response(200, content=_zip("readme.txt", b"no fit here"))
        if activity_id in self.tcx:
            return httpx.Response(
                200, content=_zip(f"{activity_id}_UNKNOWN.tcx", self.tcx[activity_id])
            )
        return httpx.Response(200, content=_zip(f"{activity_id}_ACTIVITY.fit", fit_bytes()))

    def sync(self, library, **kwargs):
        client = httpx.Client(transport=httpx.MockTransport(self.handler))
        return GarminSync(
            library,
            lambda: "fake-test-secret",
            client,
            download_pause_s=0,
            archive_pause_s=0,
            **kwargs,
        )


def test_plain_text_jwt_token():
    fake = FakeGarmin()
    with httpx.Client(transport=httpx.MockTransport(fake.handler)) as http:
        client = PersonalTokenClient(lambda: "fake-test-secret", http)
        assert client.token().startswith("eyJ")


def test_garmin_requires_connect_per_library(library):
    sync = FakeGarmin().sync(library)
    assert not sync.enabled()
    with pytest.raises(GarminNotConfigured):
        sync.run()
    assert sync.maybe_run() is None


def test_garmin_backfill_then_incremental(library):
    fake = FakeGarmin(count=5)
    sync = fake.sync(library)
    sync.connect()
    first = sync.run()
    assert first.pop("resting_days") == 1
    assert first == {"discovered": 5, "imported": 5, "failed": 0, "skipped_manual": 0}
    assert fake.downloads == [1000, 1001, 1002, 1003, 1004]  # oldest first
    Worker(library).drain()
    assert library.list_activities()
    # Nothing new: no downloads, cursor holds the newest start.
    fake.downloads.clear()
    assert sync.run()["discovered"] == 0
    assert fake.downloads == []
    # A new activity plus one recorded late (inside the overlap window) are both found.
    newest = max(i["beginTimestamp"] for i in fake.items)
    fake.items.append({"activityId": 2000, "beginTimestamp": newest + 3_600_000})
    fake.items.append({"activityId": 2001, "beginTimestamp": newest - 86_400_000})
    fake.items.append({"activityId": 2002, "manualActivity": True, "beginTimestamp": newest})
    result = sync.run()
    assert sorted(fake.downloads) == [2000, 2001]
    assert result["skipped_manual"] == 1
    assert sync.status()["imported_activities"] == 7


def test_garmin_incremental_stops_at_synced_history(library):
    fake = FakeGarmin(count=250)
    sync = fake.sync(library)
    sync.connect()
    sync.run()
    calls = fake.list_calls
    sync.run()
    assert fake.list_calls - calls == 1  # one page reaches already-synced history


def test_garmin_bad_activity_does_not_block_others(library):
    fake = FakeGarmin(count=3)
    fake.broken = {1001}
    sync = fake.sync(library)
    sync.connect()
    result = sync.run()
    assert result["imported"] == 2 and result["failed"] == 1
    status = sync.status()
    assert status["download_failures"] == 1
    assert "could not be downloaded" in status["last_error"]
    # Retried on later runs, then skipped after MAX_ATTEMPTS until --retry-failed.
    sync.run(full=True)
    sync.run(full=True)
    fake.downloads.clear()
    assert sync.run(full=True)["discovered"] == 0
    fake.broken = set()
    assert sync.run(full=True, retry_failed=True)["imported"] == 1


def test_garmin_rejected_key_keeps_cursor_and_backs_off(library):
    now = [1_000_000.0]
    fake = FakeGarmin(count=2)
    sync = fake.sync(library, clock=lambda: now[0])
    sync.connect()
    sync.run()
    cursor = sync.status()["newest_activity_start"]
    fake.token_status = 401
    sync.tokens.invalidate()
    assert sync.maybe_run() is None
    status = sync.status()
    assert status["newest_activity_start"] == cursor
    assert "create a new key" in status["last_error"]
    assert "fake-test-secret" not in status["last_error"]
    fake.token_status = 200
    now[0] += 60
    assert sync.maybe_run() is None  # still backing off
    now[0] += 7 * 3600
    assert sync.maybe_run() is not None


TCX = b"""<TrainingCenterDatabase xmlns="http://www.garmin.com/xmlschemas/TrainingCenterDatabase/v2"><Activities><Activity Sport="Running">
<Id>2014-01-21T12:00:00Z</Id><Lap StartTime="2014-01-21T12:00:00Z"><TotalTimeSeconds>60</TotalTimeSeconds><DistanceMeters>300</DistanceMeters>
<Track><Trackpoint><Time>2014-01-21T12:00:00Z</Time><DistanceMeters>0</DistanceMeters></Trackpoint>
<Trackpoint><Time>2014-01-21T12:01:00Z</Time><DistanceMeters>300</DistanceMeters></Trackpoint></Track></Lap></Activity></Activities></TrainingCenterDatabase>"""


def test_garmin_old_activity_arrives_as_tcx(library):
    fake = FakeGarmin(count=1)
    fake.tcx = {1000: TCX}
    sync = fake.sync(library)
    sync.connect()
    assert sync.run()["imported"] == 1
    with library.db.connect() as c:
        assert c.execute("SELECT format FROM imports").fetchone()[0] == "tcx"


def test_garmin_summaries_and_comparison(library):
    from skrita.validation import compare_garmin

    fake = FakeGarmin(count=2)
    for item in fake.items:
        item.update(
            {
                "distance": 300.0,
                "elapsedDuration": 60.0,
                "duration": 60.0,
                "movingDuration": 60.0,
                "elevationGain": 0.0,
            }
        )
    sync = fake.sync(library)
    sync.connect()
    sync.run()
    Worker(library).drain()
    with library.db.connect() as c:
        assert c.execute("SELECT count(*) FROM provider_summaries").fetchone()[0] == 2
    report = compare_garmin(library)
    assert report["metrics"]["elapsed_s"]["compared"] >= 1
    assert report["metrics"]["elapsed_s"]["within_tolerance"] == 1.0
    assert report["metrics"]["moving_time_s"]["within_tolerance"] == 1.0
    assert "filtered_gain_m" in report["metrics"]
    assert "ascent_m" in report["metrics"]


def test_garmin_key_expiry_warning(library):
    from datetime import date, timedelta

    sync = FakeGarmin().sync(library)
    sync.connect()
    status = sync.set_key_expiry(date.today() + timedelta(days=10))
    assert status["key_days_left"] == 10 and status["key_expiry_warning"]
    assert not sync.set_key_expiry(date.today() + timedelta(days=200))["key_expiry_warning"]


def test_sync_now_request_runs_before_interval(library):
    now = [1_000_000.0]
    fake = FakeGarmin(count=1)
    sync = fake.sync(library, clock=lambda: now[0])
    sync.connect()
    assert sync.maybe_run() is not None
    assert sync.maybe_run() is None  # not due for 15 minutes
    sync.request()
    assert sync.maybe_run() is not None  # Sync now
    assert sync.maybe_run() is None


def test_sync_now_api(library):
    from fastapi.testclient import TestClient

    from skrita.api import create_app

    headers = {"X-Skrita-Client": "local"}
    without = TestClient(create_app(library.settings))
    assert without.post("/api/garmin/sync", headers=headers).status_code == 409
    sync = FakeGarmin().sync(library)
    client = TestClient(create_app(library.settings, sync))
    assert "garmin_sync_now" in client.get("/api/capabilities").json()["features"]
    assert client.post("/api/garmin/sync", headers=headers).status_code == 409  # not connected
    sync.connect()
    assert client.post("/api/garmin/sync", headers=headers).status_code == 202
    assert sync._requested


def test_resting_heart_rate_backfills_once_then_overlaps(library):
    now = [1_000_000.0]
    fake = FakeGarmin(count=1)
    sync = fake.sync(library, clock=lambda: now[0])
    sync.connect()
    sync.run()  # activities are not decoded yet, so only today is requested
    Worker(library).drain()  # the synthetic recordings start on 2026-01-01
    sync.run()
    assert len(fake.daily_requests) == 1  # not on every 15-minute check
    now[0] += 4 * 3600
    assert sync.run()["resting_days"] >= 1
    assert fake.daily_requests[1][0] == "2026-01-01"
    count = len(fake.daily_requests)
    now[0] += 4 * 3600
    sync.run()
    assert len(fake.daily_requests) == count + 1  # only the recent overlap
    assert fake.daily_requests[-1][0] > "2026-01-01"


def test_resting_heart_rate_failure_never_fails_activity_sync(library):
    fake = FakeGarmin(count=2)
    fake.daily_status = 403
    sync = fake.sync(library)
    sync.connect()
    result = sync.run()
    assert result["imported"] == 2 and result["resting_days"] is None
    assert sync.status()["last_error"] is None
