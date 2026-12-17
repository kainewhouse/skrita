import logging
import sqlite3
import threading
import time

from skrita.jobs import Queue, now_iso
from skrita.library import Library
from skrita.parsers import ParseError


class Worker:
    def __init__(self, library: Library):
        self.library = library
        self.queue = Queue(library.db)

    def scan_inbox(self) -> dict:
        result = {"submitted": 0, "unchanged": 0, "errors": 0}
        for path in sorted(self.library.settings.inbox.rglob("*")):
            if (
                path.is_symlink()
                or not path.is_file()
                or path.suffix.lower() not in {".fit", ".gpx", ".tcx"}
            ):
                continue
            # Never follow a parent-directory symlink out of the configured inbox.
            if not path.resolve().is_relative_to(self.library.settings.inbox.resolve()):
                continue
            relative = str(path.relative_to(self.library.settings.inbox))
            try:
                before = path.stat()
            except FileNotFoundError:
                # A producer can rename/remove a file after the directory scan.
                continue
            if time.time() - before.st_mtime < 2:
                continue
            with self.library.db.connect() as c:
                previous = c.execute(
                    "SELECT * FROM inbox_files WHERE path=?", (relative,)
                ).fetchone()
            if (
                previous
                and previous["last_error"] is None
                and previous["size"] == before.st_size
                and previous["modified_ns"] == before.st_mtime_ns
            ):
                result["unchanged"] += 1
                continue
            hash_, error = None, None
            try:
                if before.st_size > self.library.settings.max_file_bytes:
                    raise ValueError("File exceeds configured size limit")
                with path.open("rb") as source:
                    data = source.read(self.library.settings.max_file_bytes + 1)
                after = path.stat()
                if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
                    continue
                hash_ = self.library.submit(data, path.name, provider="inbox")["import_hash"]
                result["submitted"] += 1
            except (OSError, ValueError) as exc:
                error = f"Inbox submission failed ({type(exc).__name__}); inspect file size/access"
                result["errors"] += 1
            with self.library.db.transaction() as c:
                c.execute(
                    """INSERT INTO inbox_files VALUES (?,?,?,?,?,?) ON CONFLICT(path) DO UPDATE SET
                    size=excluded.size,modified_ns=excluded.modified_ns,import_hash=excluded.import_hash,
                    last_error=excluded.last_error,last_seen=excluded.last_seen""",
                    (relative, before.st_size, before.st_mtime_ns, hash_, error, now_iso()),
                )
        return result

    def run_one(self) -> bool:
        job = self.queue.claim()
        if job is None:
            return False
        stop = threading.Event()

        def heartbeat():
            while not stop.wait(self.queue.lease_seconds / 3):
                self.queue.heartbeat(job["id"])

        keeper = threading.Thread(target=heartbeat, daemon=True)
        keeper.start()
        try:
            if job["kind"] == "decode":
                self.library.decode_import(job["payload"]["hash"])
            elif job["kind"] == "analyze":
                self.library.analyze_activity(job["payload"]["activity_id"])
            elif job["kind"] == "training":
                self.library.training.calculate_activity(job["payload"]["activity_id"])
            elif job["kind"] == "power":
                self.library.power.calculate_activity(job["payload"]["activity_id"])
            elif job["kind"] == "pace":
                self.library.pace.calculate_activity(job["payload"]["activity_id"])
            elif job["kind"] == "thresholds":
                self.library.physiology.read_import(job["payload"]["hash"])
            else:
                raise ValueError("Unknown job kind")
            self.queue.finish(job["id"])
        except Exception as exc:
            permanent = isinstance(exc, (ParseError, ValueError, KeyError))
            error = (
                str(exc)
                if isinstance(exc, ParseError)
                else f"{type(exc).__name__} during {job['kind']}; retry or inspect pipeline"
            )
            self.queue.fail(job, error, permanent)
            if job["kind"] == "decode":
                with self.library.db.transaction() as c:
                    c.execute(
                        "UPDATE imports SET status='failed',error=? WHERE hash=?",
                        (error, job["payload"]["hash"]),
                    )
        finally:
            stop.set()
            keeper.join(timeout=2)
        return True

    def drain(self, limit: int = 10_000) -> int:
        count = 0
        while count < limit and self.run_one():
            count += 1
        return count

    def run(self, stop: threading.Event | None = None):
        stop = stop or threading.Event()
        while not stop.is_set():
            try:
                self.scan_inbox()
                self.drain()
            except (OSError, sqlite3.Error) as exc:
                # Offline volumes/transient database locks must not silently kill
                # the background thread. Leased jobs remain recoverable.
                logging.getLogger(__name__).warning(
                    "Worker cycle interrupted (%s); retrying", type(exc).__name__
                )
            stop.wait(self.library.settings.poll_seconds)
