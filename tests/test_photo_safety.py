"""Photo retention failures and cross-process reader/cleanup races; synthetic only."""

import fcntl
import multiprocessing
import sqlite3
from contextlib import contextmanager
from pathlib import Path

import pytest
from conftest import gpx_bytes
from test_photos import jpeg

import skrita.backup as backup_module
import skrita.photo_store as photo_module
from skrita.backup import backup_library, restore_library, verify_backup
from skrita.config import Settings
from skrita.library import Library
from skrita.photo_store import PhotoStore
from skrita.storage import digest
from skrita.worker import Worker


@pytest.fixture
def photo_library(library):
    library.submit(gpx_bytes(), "synthetic.gpx")
    Worker(library).drain()
    activity_id = library.list_activities()[0]["id"]
    store = PhotoStore(library)
    photo, _ = store.add(activity_id, jpeg(640, 480))
    store.put_derivative(activity_id, photo["id"], "display", jpeg(320, 240))
    return library, store, activity_id, photo["id"]


def blob_path(library, data):
    hash_ = digest(data)
    return library.settings.data_dir / f"photos/{hash_[:2]}/{hash_}.jpg"


def test_cleanup_commit_failure_keeps_all_database_blobs(photo_library, monkeypatch):
    library, store, activity_id, photo_id = photo_library
    with library.db.transaction() as c:
        c.execute("DELETE FROM activity_photos WHERE id=?", (photo_id,))
    original_connect = library.db.connect

    class CommitFails:
        def __init__(self, connection):
            self.connection = connection

        def __getattr__(self, name):
            return getattr(self.connection, name)

        def commit(self):
            raise sqlite3.OperationalError("simulated commit failure")

    @contextmanager
    def failing_connect():
        with original_connect() as c:
            yield CommitFails(c)

    data = [jpeg(640, 480), jpeg(320, 240)]
    with monkeypatch.context() as patch:
        patch.setattr(library.db, "connect", failing_connect)
        with pytest.raises(sqlite3.OperationalError, match="commit failure"):
            store._collect([digest(value) for value in data])
    with library.db.connect() as c:
        assert c.execute("SELECT count(*) FROM photo_blobs").fetchone()[0] == 2
    assert all(blob_path(library, value).read_bytes() == value for value in data)
    backup_library(library, library.settings.data_dir.parent / "after-failure")
    verify_backup(library.settings.data_dir.parent / "after-failure")


def test_unlink_failure_leaves_unreferenced_orphan_and_reupload_works(photo_library, monkeypatch):
    library, store, activity_id, photo_id = photo_library
    original = jpeg(640, 480)
    path = blob_path(library, original)
    unlink = Path.unlink

    def fail_unlink(self, *args, **kwargs):
        if self == path:
            raise OSError("simulated unlink failure")
        return unlink(self, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "unlink", fail_unlink)
        with pytest.raises(OSError, match="unlink failure"):
            store.delete(activity_id, photo_id)
    assert path.read_bytes() == original
    with library.db.connect() as c:
        assert c.execute("SELECT count(*) FROM photo_blobs").fetchone()[0] == 0
        assert c.execute("SELECT count(*) FROM activity_photos").fetchone()[0] == 0
    destination = library.settings.data_dir.parent / "after-unlink-failure"
    backup_library(library, destination)
    assert not any(path.startswith("photos/") for path in verify_backup(destination)["files"])
    store.add(activity_id, original)
    assert store.read(activity_id, photo_id, "original")[0] == original


def _mutate_from_process(root, activity_id, photo_id, mode, ready, start, blocked):
    """Probe the OS lock before mutating, proving another process actually pins it."""
    library = Library(Settings(Path(root)))
    store = PhotoStore(library)
    lock = photo_module.photo_blob_lock

    @contextmanager
    def observed_lock(library, *, exclusive=False):
        if exclusive and not blocked.is_set():
            with (Path(root) / ".photo-blobs.lock").open("rb") as handle:
                try:
                    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    blocked.set()
                else:
                    fcntl.flock(handle, fcntl.LOCK_UN)
                    raise AssertionError("reader did not pin photo retention across processes")
        with lock(library, exclusive=exclusive):
            yield

    photo_module.photo_blob_lock = observed_lock
    ready.set()
    assert start.wait(10), "parent never reached the race window"
    if mode == "delete":
        store.delete(activity_id, photo_id)
    elif mode == "replace":
        store.put_derivative(activity_id, photo_id, "display", jpeg(160, 120))
    elif mode == "add":
        store.add(activity_id, jpeg(640, 480))
    else:
        raise AssertionError(mode)


@contextmanager
def competing_mutation(photo_library, mode):
    library, _, activity_id, photo_id = photo_library
    context = multiprocessing.get_context("spawn")
    ready, start, blocked = (context.Event() for _ in range(3))
    process = context.Process(
        target=_mutate_from_process,
        args=(str(library.settings.data_dir), activity_id, photo_id, mode, ready, start, blocked),
    )
    process.start()
    try:
        assert ready.wait(10), "child did not initialize"
        yield start, blocked
        process.join(10)
        assert not process.is_alive(), "mutation stayed blocked after reader released its lock"
        assert process.exitcode == 0
    finally:
        if process.is_alive():
            process.terminate()
        process.join(10)


@pytest.mark.parametrize("mutation", ["delete", "replace"])
def test_online_backup_pins_snapshot_photos_across_processes(photo_library, monkeypatch, mutation):
    library, _, activity_id, photo_id = photo_library
    destination = library.settings.data_dir.parent / "snapshot"
    copyfile = backup_module.shutil.copyfile
    reached_window = False
    with competing_mutation(photo_library, mutation) as (start, blocked):

        def copy_after_mutation_attempt(source, target, *args, **kwargs):
            nonlocal reached_window
            if "photos" in Path(source).parts and not reached_window:
                reached_window = True
                start.set()
                assert blocked.wait(10), "cleanup did not reach the pinned-copy window"
            return copyfile(source, target, *args, **kwargs)

        monkeypatch.setattr(backup_module.shutil, "copyfile", copy_after_mutation_attempt)
        backup_library(library, destination)
    assert reached_window
    verify_backup(destination)
    restored = library.settings.data_dir.parent / "restored"
    restore_library(destination, restored)
    restored_store = PhotoStore(Library(Settings(restored)))
    assert restored_store.read(activity_id, photo_id, "original")[0] == jpeg(640, 480)
    assert restored_store.read(activity_id, photo_id, "display")[0] == jpeg(320, 240)
    if mutation == "replace":
        assert PhotoStore(library).read(activity_id, photo_id, "display")[0] == jpeg(160, 120)
    else:
        assert PhotoStore(library).photos(activity_id)["photos"] == []


def test_read_pins_bytes_after_database_lookup(photo_library, monkeypatch):
    library, store, activity_id, photo_id = photo_library
    original = jpeg(640, 480)
    path = blob_path(library, original)
    read_bytes = Path.read_bytes
    with competing_mutation(photo_library, "delete") as (start, blocked):

        def read_after_delete_attempt(self):
            if self == path:
                start.set()
                assert blocked.wait(10), "cleanup did not reach the pinned-read window"
            return read_bytes(self)

        monkeypatch.setattr(Path, "read_bytes", read_after_delete_attempt)
        assert store.read(activity_id, photo_id, "original")[0] == original
    assert not path.exists()


def test_reupload_waits_for_committed_cleanup_unlink(photo_library, monkeypatch):
    library, store, activity_id, photo_id = photo_library
    original = jpeg(640, 480)
    path = blob_path(library, original)
    unlink = Path.unlink
    with competing_mutation(photo_library, "add") as (start, blocked):

        def unlink_after_upload_attempt(self, *args, **kwargs):
            if self == path:
                with library.db.connect() as c:
                    assert not c.execute(
                        "SELECT 1 FROM photo_blobs WHERE hash=?", (digest(original),)
                    ).fetchone()
                start.set()
                assert blocked.wait(10), "re-upload did not wait for cleanup's unlink"
            return unlink(self, *args, **kwargs)

        monkeypatch.setattr(Path, "unlink", unlink_after_upload_attempt)
        assert store.delete(activity_id, photo_id) == 2
    assert store.read(activity_id, photo_id, "original")[0] == original
