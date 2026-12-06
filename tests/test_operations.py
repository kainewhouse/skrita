import json
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from conftest import gpx_bytes, track

from not_strava.backup import backup_library, restore_library, verify_backup
from not_strava.config import Settings
from not_strava.diagnostics import inspect_library
from not_strava.jobs import Queue, enqueue
from not_strava.library import Library, SourceRevisionError
from not_strava.worker import Worker


def test_backup_restore_rebuild_and_corruption(library, tmp_path):
    library.submit(gpx_bytes(), "ride.gpx")
    Worker(library).drain()
    id_ = library.list_activities()[0]["id"]
    library.create_segment(id_, 40, 120, "Example")
    Worker(library).drain()
    destination = tmp_path / "snapshot"
    backup_library(library, destination)
    assert len(verify_backup(destination)["files"]) == 3
    restore_library(destination, tmp_path / "restored")
    restored = Library(Settings(tmp_path / "restored"))
    assert restored.records() == library.records()
    assert restored.activity(id_)[1] == library.activity(id_)[1]
    restored.rebuild()
    Worker(restored).drain()
    assert restored.records() == library.records()
    with pytest.raises(ValueError, match="already exist"):
        restore_library(destination, tmp_path / "restored")
    stream = next(destination.rglob("*.gz"))
    stream.write_bytes(b"corruption")
    with pytest.raises(ValueError, match="checksum"):
        verify_backup(destination)


def test_backup_manifest_cannot_escape_source(library, tmp_path):
    destination = tmp_path / "snapshot"
    backup_library(library, destination)
    manifest_path = destination / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["files"]["../outside"] = "anything"
    manifest_path.write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="Unsafe"):
        verify_backup(destination)


def test_queue_claim_is_exclusive_and_recovers_leases(library):
    with library.db.transaction() as c:
        id_ = enqueue(c, "test", "same", {})
        assert enqueue(c, "test", "same", {}) == id_
    queues = [Queue(library.db, worker_id=str(i)) for i in range(2)]
    with ThreadPoolExecutor(max_workers=2) as pool:
        claims = list(pool.map(lambda q: q.claim(), queues))
    assert sum(claim is not None for claim in claims) == 1
    with library.db.transaction() as c:
        c.execute("UPDATE jobs SET lease_until=0 WHERE id=?", (id_,))
    recovered = Queue(library.db, "recovery")
    claim = recovered.claim()
    assert claim["attempts"] == 2
    # An old worker cannot finish the new owner's job.
    for queue in queues:
        queue.finish(id_)
    with library.db.connect() as c:
        assert c.execute("SELECT status FROM jobs WHERE id=?", (id_,)).fetchone()[0] == "running"
    recovered.finish(id_)
    assert recovered.claim() is None


def test_job_backoff_manual_retry_and_terminal_expiry(library):
    with library.db.transaction() as c:
        id_ = enqueue(c, "test", "test", {})
    queue = Queue(library.db)
    job = queue.claim()
    queue.fail(job, "temporary")
    assert queue.claim() is None
    with library.db.transaction() as c:
        c.execute("UPDATE jobs SET available_at=0,attempts=3 WHERE id=?", (id_,))
    assert queue.claim()["attempts"] == 4
    with library.db.transaction() as c:
        c.execute("UPDATE jobs SET lease_until=0 WHERE id=?", (id_,))
    assert queue.claim() is None
    assert queue.retry(id_)
    assert queue.claim()["attempts"] == 1


def test_rerun_requested_while_job_finishes_is_not_lost(library):
    with library.db.transaction() as c:
        id_ = enqueue(c, "test", "race", {})
    queue = Queue(library.db)
    assert queue.claim()["id"] == id_
    # Segment creation can commit after analysis writes but before job completion.
    with library.db.transaction() as c:
        enqueue(c, "test", "race", {}, rerun=True)
    queue.finish(id_)
    assert queue.claim()["attempts"] == 1
    queue.finish(id_)
    assert queue.claim() is None


def test_stable_inbox_idempotence_and_partial_downloads(library):
    path = library.settings.inbox / "ride.gpx"
    path.write_bytes(gpx_bytes())
    worker = Worker(library)
    assert worker.scan_inbox()["submitted"] == 0
    old = time.time() - 10
    os.utime(path, (old, old))
    assert worker.scan_inbox()["submitted"] == 1
    assert worker.scan_inbox()["unchanged"] == 1
    (library.settings.inbox / "unfinished.gpx.part").write_bytes(b"partial")
    worker.drain()
    assert len(library.list_activities()) == 1


def test_exclusion_persists_through_rebuild_and_new_segment_versions(library):
    library.submit(gpx_bytes(), "ride.gpx")
    library.submit(gpx_bytes(track(step_s=2, shift_s=86400)), "slow.gpx")
    worker = Worker(library)
    worker.drain()
    best = next(r for r in library.records() if r["kind"] == "distance" and r["target"] == 1000)
    assert library.set_excluded("record", best["id"], True)
    replacement = next(
        r for r in library.records() if r["kind"] == "distance" and r["target"] == 1000
    )
    assert replacement["value"] > best["value"]
    segment = library.create_segment(best["activity_id"], 40, 120, "First version")
    worker.drain()
    with library.db.connect() as c:
        effort_id = c.execute("SELECT id FROM segment_efforts LIMIT 1").fetchone()[0]
    library.set_excluded("segment", effort_id, True)
    library.rebuild()
    worker.drain()
    with library.db.connect() as c:
        assert (
            c.execute("SELECT excluded FROM segment_efforts WHERE id=?", (effort_id,)).fetchone()[0]
            == 1
        )
    revised = library.create_segment(best["activity_id"], 45, 125, "Second version", segment["id"])
    worker.drain()
    assert revised["version"] == 2
    with library.db.connect() as c:
        assert c.execute("SELECT count(*) FROM segment_versions").fetchone()[0] == 2
        assert c.execute("SELECT count(*) FROM segment_efforts").fetchone()[0] == 4


def test_changed_provider_record_is_not_silently_duplicated(library):
    library.submit(gpx_bytes(), "ride.gpx", "test", "personal", "external-1")
    with pytest.raises(SourceRevisionError):
        library.submit(gpx_bytes(track(step_s=2)), "ride.gpx", "test", "personal", "external-1")
    Worker(library).drain()
    assert len(library.list_activities()) == 1


def test_reviews_survive_missing_derived_results_and_boundary_shifts(library):
    library.submit(gpx_bytes(), "ride.gpx")
    worker = Worker(library)
    worker.drain()
    id_ = library.list_activities()[0]["id"]
    library.create_segment(id_, 40, 120, "Test")
    worker.drain()
    best = library.records()[0]
    library.set_excluded("record", best["id"], True)
    with library.db.connect() as c:
        effort = dict(c.execute("SELECT * FROM segment_efforts").fetchone())
    library.set_excluded("segment", effort["id"], True)
    # Simulate a calculation release that temporarily produces no valid efforts.
    with library.db.transaction() as c:
        c.execute("DELETE FROM best_efforts")
        c.execute("DELETE FROM segment_efforts")
        c.execute(
            "UPDATE segment_reviews SET start=?,end=?",
            ("2026-01-01T12:00:41+00:00", "2026-01-01T12:02:01+00:00"),
        )
    library.rebuild()
    worker.drain()
    with library.db.connect() as c:
        assert (
            c.execute("SELECT excluded FROM best_efforts WHERE id=?", (best["id"],)).fetchone()[0]
            == 1
        )
        assert c.execute("SELECT excluded FROM segment_efforts").fetchone()[0] == 1
    assert library.set_excluded("segment", effort["id"], False)
    library.rebuild()
    worker.drain()
    with library.db.connect() as c:
        assert c.execute("SELECT excluded FROM segment_efforts").fetchone()[0] == 0


def test_old_segment_matches_are_removed_when_track_no_longer_qualifies(library):
    library.submit(gpx_bytes(), "ride.gpx")
    Worker(library).drain()
    id_ = library.list_activities()[0]["id"]
    library.create_segment(id_, 40, 120, "Test")
    Worker(library).drain()
    _, activity = library.activity(id_)
    for sample in activity.samples:
        sample.latitude = sample.longitude = None
    stream_hash, stream_path = library.archive.canonical(activity)
    with library.db.transaction() as c:
        c.execute(
            "UPDATE activities SET stream_hash=?,stream_path=? WHERE id=?",
            (stream_hash, stream_path, id_),
        )
    library.analyze_activity(id_)
    with library.db.connect() as c:
        assert c.execute("SELECT count(*) FROM segment_efforts").fetchone()[0] == 0


def test_doctor_detects_damaged_original(library):
    library.submit(gpx_bytes(), "ride.gpx")
    Worker(library).drain()
    assert inspect_library(library)["ok"]
    with library.db.connect() as c:
        relative = c.execute("SELECT original_path FROM imports").fetchone()[0]
    library.archive.resolve(relative).write_bytes(b"damaged")
    result = inspect_library(library)
    assert not result["ok"]
    assert result["errors"][0]["kind"] == "original"


def test_worker_survives_transient_scan_failure(library, monkeypatch):
    library.settings = Settings(library.settings.data_dir, poll_seconds=0.001)
    worker = Worker(library)
    stop = threading.Event()
    calls = []

    def scan():
        calls.append(1)
        if len(calls) == 1:
            raise OSError("temporary volume failure")
        stop.set()

    monkeypatch.setattr(worker, "scan_inbox", scan)
    worker.run(stop)
    assert len(calls) == 2


def test_inbox_retries_unchanged_file_after_transient_submission_error(library, monkeypatch):
    path = library.settings.inbox / "recover.gpx"
    path.write_bytes(gpx_bytes())
    os.utime(path, (time.time() - 10, time.time() - 10))
    original = library.submit
    calls = []

    def submit(*args, **kwargs):
        calls.append(1)
        if len(calls) == 1:
            raise OSError("temporary storage outage")
        return original(*args, **kwargs)

    monkeypatch.setattr(library, "submit", submit)
    worker = Worker(library)
    assert worker.scan_inbox()["errors"] == 1
    assert worker.scan_inbox()["submitted"] == 1
    assert worker.scan_inbox()["unchanged"] == 1
    worker.drain()
    assert len(library.list_activities()) == 1
