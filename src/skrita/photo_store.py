"""Persistence for activity photos: content-addressed blobs and per-activity order.

See docs/ARCHITECTURE.md § Activity photos for the storage and privacy contract.
"""

import fcntl
import os
import sqlite3
from contextlib import contextmanager
from datetime import UTC, datetime

from skrita.jobs import now_iso
from skrita.library import Library, stable_id
from skrita.photos import (
    DERIVATIVE_LIMITS,
    MAX_ORIGINAL_BYTES,
    MEDIA_TYPES,
    PhotoError,
    sniff,
    validate_derivative,
)
from skrita.storage import atomic_write, digest

VARIANTS = ("original", "display", "thumbnail")
MAX_PHOTOS_PER_ACTIVITY = 200


@contextmanager
def photo_blob_lock(library: Library, *, exclusive: bool = False):
    """Pin photo files across DB snapshots and byte reads, including other processes.

    Always take this lock before opening a database transaction. Keep the lock file
    in place: unlinking it would allow independent locks on different inodes.
    """
    path = library.settings.data_dir / ".photo-blobs.lock"
    fd = os.open(path, os.O_CREAT | os.O_RDWR, 0o600)
    with os.fdopen(fd, "rb") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH)
        try:
            yield
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


def photo_id(activity_id: str, original_hash: str) -> str:
    return stable_id(f"photo:{activity_id}:{original_hash}")


def normalize_captured_at(value: str | None) -> str | None:
    if value is None or value == "":
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        raise PhotoError("captured_at must be an ISO 8601 date-time") from None
    if parsed.tzinfo is None:
        raise PhotoError("captured_at needs a UTC offset; omit it when unknown")
    return parsed.astimezone(UTC).isoformat()


class PhotoStore:
    def __init__(self, library: Library):
        self.library = library
        self.db = library.db
        self.archive = library.archive

    # Reads

    def _require_activity(self, c: sqlite3.Connection, activity_id: str) -> None:
        row = c.execute(
            "SELECT 1 FROM activities WHERE id=? AND deleted_at IS NULL", (activity_id,)
        ).fetchone()
        if row is None:
            raise KeyError("Activity not found")

    def _rows(self, c: sqlite3.Connection, activity_id: str) -> list[sqlite3.Row]:
        return c.execute(
            "SELECT * FROM activity_photos WHERE activity_id=? ORDER BY position,id",
            (activity_id,),
        ).fetchall()

    def _blob(self, c: sqlite3.Connection, hash_: str | None) -> dict | None:
        if hash_ is None:
            return None
        row = c.execute(
            "SELECT hash,media_type,byte_count,width,height FROM photo_blobs WHERE hash=?",
            (hash_,),
        ).fetchone()
        if row is None:
            return None
        return {
            "sha256": row["hash"],
            "media_type": row["media_type"],
            "byte_count": row["byte_count"],
            "width": row["width"],
            "height": row["height"],
        }

    def _describe(self, c: sqlite3.Connection, row: sqlite3.Row, first: bool) -> dict:
        variants = {
            "original": self._blob(c, row["original_hash"]),
            "display": self._blob(c, row["display_hash"]),
            "thumbnail": self._blob(c, row["thumbnail_hash"]),
        }
        sized = variants["display"] or variants["original"] or {}
        return {
            "id": row["id"],
            "activity_id": row["activity_id"],
            "position": row["position"],
            "cover": first,
            "captured_at": row["captured_at"],
            "created_at": row["created_at"],
            "width": sized.get("width"),
            "height": sized.get("height"),
            **variants,
        }

    def _listing(self, c: sqlite3.Connection, activity_id: str) -> dict:
        rows = self._rows(c, activity_id)
        return {
            "activity_id": activity_id,
            "photos": [self._describe(c, row, index == 0) for index, row in enumerate(rows)],
            "limits": {
                "original_bytes": MAX_ORIGINAL_BYTES,
                "display_bytes": DERIVATIVE_LIMITS["display"][0],
                "display_long_edge": DERIVATIVE_LIMITS["display"][1],
                "thumbnail_bytes": DERIVATIVE_LIMITS["thumbnail"][0],
                "thumbnail_long_edge": DERIVATIVE_LIMITS["thumbnail"][1],
                "photos_per_activity": MAX_PHOTOS_PER_ACTIVITY,
            },
        }

    def photos(self, activity_id: str) -> dict:
        with self.db.connect() as c:
            c.execute("BEGIN")
            try:
                self._require_activity(c, activity_id)
                return self._listing(c, activity_id)
            finally:
                c.rollback()

    def _photo(self, c: sqlite3.Connection, activity_id: str, id_: str) -> sqlite3.Row:
        self._require_activity(c, activity_id)
        row = c.execute(
            "SELECT * FROM activity_photos WHERE id=? AND activity_id=?", (id_, activity_id)
        ).fetchone()
        if row is None:
            raise KeyError("Photo not found")
        return row

    def describe(self, activity_id: str, id_: str) -> dict:
        with self.db.connect() as c:
            row = self._photo(c, activity_id, id_)
            first = self._rows(c, activity_id)[0]["id"] == id_
            return self._describe(c, row, first)

    def read(self, activity_id: str, id_: str, variant: str) -> tuple[bytes, str, str]:
        """Return (bytes, media type, extension); hash-verified. KeyError when missing."""
        with photo_blob_lock(self.library):
            with self.db.connect() as c:
                row = self._photo(c, activity_id, id_)
                hash_ = row[f"{variant}_hash"]
                blob = (
                    c.execute("SELECT * FROM photo_blobs WHERE hash=?", (hash_,)).fetchone()
                    if hash_
                    else None
                )
            if blob is None:
                raise KeyError(f"No {variant} image for this photo")
            data = self.archive.resolve(blob["path"]).read_bytes()
        if digest(data) != blob["hash"]:
            raise OSError("Photo checksum mismatch")
        return data, blob["media_type"], MEDIA_TYPES[blob["media_type"]]

    # Writes

    def _put_blob(
        self,
        c: sqlite3.Connection,
        data: bytes,
        media_type: str,
        width: int | None,
        height: int | None,
    ) -> str:
        """Write a content-addressed blob and its row. Call inside a write transaction."""
        hash_ = digest(data)
        relative = f"photos/{hash_[:2]}/{hash_}{MEDIA_TYPES[media_type]}"
        path = self.archive.resolve(relative)
        if path.exists():
            if digest(path.read_bytes()) != hash_:
                raise ValueError("Existing content-addressed photo file is corrupt")
        else:
            # A prior interrupted upload may have left no file or row.
            atomic_write(path, data)
        c.execute(
            """INSERT OR IGNORE INTO photo_blobs(hash,path,media_type,byte_count,width,height,created_at)
            VALUES (?,?,?,?,?,?,?)""",
            (hash_, relative, media_type, len(data), width, height, now_iso()),
        )
        return hash_

    def add(
        self, activity_id: str, data: bytes, captured_at: str | None = None
    ) -> tuple[dict, bool]:
        """Attach an original. Returns (photo, created); identical bytes are idempotent."""
        if not data:
            raise PhotoError("Empty upload")
        if len(data) > MAX_ORIGINAL_BYTES:
            raise PhotoError("Photo exceeds the 25 MiB limit")
        info = sniff(data)
        captured = normalize_captured_at(captured_at)
        hash_ = digest(data)
        id_ = photo_id(activity_id, hash_)
        with photo_blob_lock(self.library, exclusive=True), self.db.transaction() as c:
            self._require_activity(c, activity_id)
            existing = c.execute("SELECT 1 FROM activity_photos WHERE id=?", (id_,)).fetchone()
            created = existing is None
            if created:
                count = c.execute(
                    "SELECT count(*),coalesce(max(position),-1) FROM activity_photos WHERE activity_id=?",
                    (activity_id,),
                ).fetchone()
                if count[0] >= MAX_PHOTOS_PER_ACTIVITY:
                    raise PhotoError("This activity already has the maximum number of photos")
                self._put_blob(c, data, info.media_type, info.width, info.height)
                c.execute(
                    """INSERT INTO activity_photos(id,activity_id,original_hash,position,captured_at,created_at)
                    VALUES (?,?,?,?,?,?)""",
                    (id_, activity_id, hash_, count[1] + 1, captured, now_iso()),
                )
            else:
                # Heal a missing file on explicit re-upload; keep the stored captured time.
                self._put_blob(c, data, info.media_type, info.width, info.height)
                if captured is not None:
                    c.execute(
                        "UPDATE activity_photos SET captured_at=coalesce(captured_at,?) WHERE id=?",
                        (captured, id_),
                    )
            row = self._photo(c, activity_id, id_)
            first = self._rows(c, activity_id)[0]["id"] == id_
            photo = self._describe(c, row, first)
        return photo, created

    def put_derivative(self, activity_id: str, id_: str, variant: str, data: bytes) -> dict:
        if variant not in DERIVATIVE_LIMITS:
            raise KeyError("Unknown photo variant")
        width, height = validate_derivative(data, variant)
        with photo_blob_lock(self.library, exclusive=True), self.db.transaction() as c:
            row = self._photo(c, activity_id, id_)
            previous = row[f"{variant}_hash"]
            hash_ = self._put_blob(c, data, "image/jpeg", width, height)
            c.execute(f"UPDATE activity_photos SET {variant}_hash=? WHERE id=?", (hash_, id_))
            photo = self._describe(
                c,
                self._photo(c, activity_id, id_),
                self._rows(c, activity_id)[0]["id"] == id_,
            )
        if previous and previous != hash_:
            self._collect([previous])
        return photo

    def reorder(self, activity_id: str, ids: list[str]) -> dict:
        with self.db.transaction() as c:
            self._require_activity(c, activity_id)
            current = [row["id"] for row in self._rows(c, activity_id)]
            if len(ids) != len(current) or set(ids) != set(current):
                raise PhotoError("photo_ids must list every photo of the activity exactly once")
            for position, id_ in enumerate(ids):
                c.execute("UPDATE activity_photos SET position=? WHERE id=?", (position, id_))
            return self._listing(c, activity_id)

    def set_cover(self, activity_id: str, id_: str) -> dict:
        with self.db.transaction() as c:
            self._photo(c, activity_id, id_)
            ids = [row["id"] for row in self._rows(c, activity_id)]
            ids.remove(id_)
            for position, other in enumerate([id_, *ids]):
                c.execute("UPDATE activity_photos SET position=? WHERE id=?", (position, other))
            return self._listing(c, activity_id)

    def delete(self, activity_id: str, id_: str) -> int:
        """Remove the association; returns how many now-unreferenced blobs were deleted."""
        with self.db.transaction() as c:
            row = self._photo(c, activity_id, id_)
            hashes = [row[f"{v}_hash"] for v in VARIANTS if row[f"{v}_hash"]]
            c.execute("DELETE FROM activity_photos WHERE id=?", (id_,))
        return self._collect(hashes)

    def _collect(self, hashes: list[str]) -> int:
        """Commit row removals before unlink; interrupted cleanup leaves only orphans.

        The file lock keeps readers/backups and re-uploads from racing the gap
        between the committed deletion and unlink. SQLite alone cannot do that.
        """
        paths = []
        with photo_blob_lock(self.library, exclusive=True):
            with self.db.transaction() as c:
                for hash_ in dict.fromkeys(hashes):
                    referenced = c.execute(
                        """SELECT 1 FROM activity_photos WHERE original_hash=?1 OR display_hash=?1
                        OR thumbnail_hash=?1 LIMIT 1""",
                        (hash_,),
                    ).fetchone()
                    if referenced:
                        continue
                    blob = c.execute(
                        "SELECT path FROM photo_blobs WHERE hash=?", (hash_,)
                    ).fetchone()
                    if blob is None:
                        continue
                    c.execute("DELETE FROM photo_blobs WHERE hash=?", (hash_,))
                    paths.append(self.archive.resolve(blob["path"]))
            for path in paths:
                path.unlink(missing_ok=True)
        return len(paths)


def referenced_photo_paths(c: sqlite3.Connection) -> list[str]:
    """Blob paths a backup must contain (empty before migration 010)."""
    if not c.execute("SELECT 1 FROM sqlite_master WHERE name='photo_blobs'").fetchone():
        return []
    return [row[0] for row in c.execute("SELECT path FROM photo_blobs")]
