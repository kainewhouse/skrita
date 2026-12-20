import json
from datetime import UTC, date, datetime, timedelta

import httpx
import pytest
from test_providers import FakeGarmin

from skrita.garmin_archive import DATASETS, GarminArchive, window_start
from skrita.providers.garmin import GarminProvider, GarminRetryableError, PersonalTokenClient
from skrita.worker import Worker

NOW = datetime(2026, 2, 20, 18, tzinfo=UTC)


class Answers:
    """Stands in for the provider; answers by path and records every request."""

    def __init__(self):
        self.requests = []
        self.override = {}

    def raw(self, path, **params):
        self.requests.append((path, params))
        for prefix, answer in self.override.items():
            if path.startswith(prefix):
                if isinstance(answer, Exception):
                    raise answer
                return answer
        if path.endswith("dailysummaries"):
            days = [{"calendarDate": d} for d in ("2026-01-05", "2026-02-01")]
            kept = [
                d for d in days if params["startDate"] <= d["calendarDate"] <= params["endDate"]
            ]
            return 200, json.dumps({"data": kept}).encode()
        return 200, json.dumps({"path": path, "keep": [1.5, None, "é"]}).encode()


@pytest.fixture
def archive(library):
    fake = FakeGarmin(count=1)  # one synthetic activity on 2026-01-01
    sync = fake.sync(library)
    sync.connect()
    sync.run()
    Worker(library).drain()
    clock = [NOW]
    result = GarminArchive(library, lambda: clock[0])
    result.clock = clock
    return result


def drain(archive, answers):
    while not archive.run(answers, limit=50, pause_s=0)["up_to_date"]:
        pass


def test_every_dataset_is_stored_unmodified_and_nothing_is_asked_twice(archive):
    answers = Answers()
    first = archive.run(answers, limit=5, pause_s=0)
    assert first == {"requests": 5, "stored": 5, "rejected": 0, "up_to_date": False}
    drain(archive, answers)
    drain(archive, answers)  # history days become known once their summaries are stored
    status = archive.status()
    assert set(status["datasets"]) == {d.name for d in DATASETS}
    assert status["remaining_requests"] == 0
    assert archive.get("sleep", "2026-02-19")["data"]["keep"] == [1.5, None, "é"]
    assert archive.get("activity", "1000")["status"] == 200
    # Older days are requested only when Garmin reported something for them.
    with archive.library.db.connect() as c:
        days = {r[0] for r in c.execute("SELECT key FROM garmin_data WHERE dataset='hrv'")}
    recent = {(NOW.date() - timedelta(days=n)).isoformat() for n in range(8)}
    assert days - recent == {"2026-01-05", "2026-02-01"}
    count = len(answers.requests)
    assert archive.run(answers, pause_s=0)["requests"] == 0
    assert len(answers.requests) == count


def test_recent_periods_refresh_and_settled_history_does_not(archive, monkeypatch):
    import skrita.garmin_archive as module

    monkeypatch.setattr(module, "now_iso", lambda: archive.clock[0].isoformat())
    answers = Answers()
    drain(archive, answers)
    drain(archive, answers)
    answers.requests.clear()
    archive.clock[0] = NOW + timedelta(hours=13)
    drain(archive, answers)
    asked = {v for _, p in answers.requests for v in p.values()} | {
        part for path, _ in answers.requests for part in path.split("/")
    }
    assert "2026-02-20" in asked and "2026-02-01" not in asked and "1000" not in asked


def test_refusals_keep_old_data_and_do_not_block_other_datasets(archive):
    answers = Answers()
    answers.override["/hrv-service/hrv/2026"] = (403, None)
    drain(archive, answers)
    refused = [p for p, _ in answers.requests if p.startswith("/hrv-service/hrv/2026")]
    assert 3 <= len(refused) <= 10
    with pytest.raises(KeyError):
        archive.get("sleep", "2020-01-01")
    assert archive.get("hrv", "2026-02-20") | {"fetched_at": None} == {
        "dataset": "hrv",
        "key": "2026-02-20",
        "status": 403,
        "fetched_at": None,
        "data": None,
    }
    before = archive.get("sleep", "2026-02-20")["data"]
    archive._store(next(d for d in DATASETS if d.name == "sleep"), "2026-02-20", 500, None)
    assert archive.get("sleep", "2026-02-20")["data"] == before


def test_rate_limit_stops_the_batch_and_a_sync_request_interrupts_it(archive):
    answers = Answers()
    assert archive.run(answers, pause_s=0, interrupted=lambda: True)["requests"] == 0
    answers.override["/userprofile-service"] = GarminRetryableError(120)
    with pytest.raises(GarminRetryableError):
        archive.run(answers, pause_s=0)
    assert len(answers.requests) < 5


def test_windows_never_exceed_the_shortest_range_limit():
    for offset in range(60):
        day = date(2026, 1, 1) + timedelta(days=offset)
        assert window_start(day) <= day < window_start(day) + timedelta(days=28)


def test_raw_provider_answers():
    fake = FakeGarmin()
    answers = {"/ok": httpx.Response(200, content=b'{"a":1.50}'), "/none": httpx.Response(204)}
    answers |= {
        "/no": httpx.Response(403),
        "/busy": httpx.Response(429),
        "/timeout": httpx.Response(504),
        "/empty": httpx.Response(200),
        "/failure": httpx.Response(500, headers={"Retry-After": "9000"}),
    }
    answers["/html"] = httpx.Response(200, text="<html>")

    def handler(request):
        if request.url.path.endswith("/token"):
            return fake.handler(request)
        return answers[request.url.path]

    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        tokens = PersonalTokenClient(lambda: "fake-test-secret", http)
        provider = GarminProvider(tokens, lambda _: False, client=http)
        assert provider.raw("/ok") == (200, b'{"a":1.50}')  # bytes exactly as received
        assert provider.raw("/none") == (204, None)
        assert provider.raw("/no") == (403, None)
        with pytest.raises(GarminRetryableError):
            provider.raw("/busy")
        assert provider.raw("/timeout") == (504, None)
        with pytest.raises(GarminRetryableError):
            provider.raw("/empty")
        with pytest.raises(GarminRetryableError) as error:
            provider.raw("/failure")
        assert error.value.retry_after_seconds == 9000
        with pytest.raises(RuntimeError):
            provider.raw("/html")


def test_history_is_skipped_for_features_the_owner_does_not_use(archive):
    answers = Answers()
    answers.override["/periodichealth-service"] = (204, None)
    drain(archive, answers)
    drain(archive, answers)
    with archive.library.db.connect() as c:
        rows = c.execute(
            "SELECT dataset,count(*) FROM garmin_data WHERE dataset IN ('menstrual-cycle','sleep')"
            " GROUP BY dataset ORDER BY dataset"
        ).fetchall()
    assert [tuple(r) for r in rows] == [("menstrual-cycle", 8), ("sleep", 10)]


def test_background_archive_backs_off_for_hours_after_a_rate_limit(library):
    now = [1_000_000.0]
    sync = FakeGarmin(count=1).sync(library, clock=lambda: now[0])
    sync.connect()
    calls = []

    def limited(limit=0):
        calls.append(now[0])
        raise GarminRetryableError(60)

    sync.sync_archive = limited
    assert sync.maybe_run()["imported"] == 1  # activities are unaffected
    now[0] += 3600
    sync.maybe_run()
    assert len(calls) == 1
    now[0] += 3601
    sync.maybe_run()
    assert len(calls) == 2


def test_retained_payload_survives_empty_refresh_and_remains_eligible_for_history(
    archive, monkeypatch
):
    import skrita.garmin_archive as module

    monkeypatch.setattr(module, "now_iso", lambda: archive.clock[0].isoformat())
    dataset = next(d for d in DATASETS if d.name == "sleep")
    for n in range(8):
        day = (NOW.date() - timedelta(days=n)).isoformat()
        archive._store(dataset, day, 200, b'{"present": true}')
        archive._store(dataset, day, 204, None)
        assert archive.get("sleep", day)["status"] == 204
        assert archive.get("sleep", day)["data"] == {"present": True}
    archive._store(dataset, NOW.date().isoformat(), 200, None)
    assert archive.get("sleep", NOW.date().isoformat())["data"] == {"present": True}
    # Retained content defeats the no-history heuristic for an all-204 recent period.
    archive._store(dataset, NOW.date().isoformat(), 204, None)
    answers = Answers()
    drain(archive, answers)
    assert archive.get("sleep", "2026-01-05")["data"] is not None


def test_existing_server_errors_retry_after_two_hours(archive, monkeypatch):
    import skrita.garmin_archive as module

    monkeypatch.setattr(module, "now_iso", lambda: archive.clock[0].isoformat())
    dataset = next(d for d in DATASETS if d.name == "sleep")
    key = NOW.date().isoformat()
    archive._store(dataset, key, 500, None)
    assert (dataset, key) not in list(archive._plan())
    archive.clock[0] += timedelta(hours=2)
    assert (dataset, key) in list(archive._plan())


def test_batch_with_skipped_requests_is_not_up_to_date(archive):
    answers = Answers()
    answers.override["/sleep-service/sleep/dailySleep"] = (403, None)
    result = archive.run(answers, limit=1000, pause_s=0)
    assert result["rejected"] >= 3
    assert result["up_to_date"] is False
