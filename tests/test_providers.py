import httpx
import pytest
from conftest import gpx_bytes, track

from not_strava.providers.base import Page, RemoteActivity, sync_page
from not_strava.providers.garmin import (
    GarminAuthError,
    GarminNotConfigured,
    GarminProvider,
    GarminRetryableError,
    PersonalTokenClient,
)
from not_strava.worker import Worker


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


def test_unverified_garmin_endpoints_fail_explicitly():
    with pytest.raises(GarminNotConfigured):
        GarminProvider().discover(None)
