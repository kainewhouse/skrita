from skrita.library import Library
from skrita.photo_store import photo_blob_lock
from skrita.storage import digest


def inspect_library(library: Library) -> dict:
    """Read-only integrity audit. Returns IDs and error categories, never raw tracks."""
    with photo_blob_lock(library):
        return _inspect_library(library)


def _inspect_library(library: Library) -> dict:
    errors = []
    with library.db.connect() as c:
        database_check = c.execute("PRAGMA integrity_check").fetchone()[0]
        foreign_keys = c.execute("PRAGMA foreign_key_check").fetchall()
        originals = c.execute("SELECT hash,original_path FROM imports").fetchall()
        streams = c.execute("""SELECT id,stream_path,stream_hash FROM activities
            UNION SELECT activity_id AS id,stream_path,stream_hash FROM canonical_revisions""").fetchall()
        photo_blobs = (
            c.execute("SELECT hash,path FROM photo_blobs").fetchall()
            if c.execute("SELECT 1 FROM sqlite_master WHERE name='photo_blobs'").fetchone()
            else []
        )
        failures = c.execute("SELECT count(*) FROM jobs WHERE status='failed'").fetchone()[0]
    for row in originals:
        try:
            if digest(library.archive.resolve(row["original_path"]).read_bytes()) != row["hash"]:
                raise ValueError("checksum")
        except (OSError, ValueError):
            errors.append({"kind": "original", "id": row["hash"], "error": "missing_or_corrupt"})
    for row in streams:
        try:
            library.archive.read_activity(row["stream_path"], row["stream_hash"])
        except (OSError, ValueError, EOFError):
            errors.append({"kind": "stream", "id": row["id"], "error": "missing_or_corrupt"})
    for row in photo_blobs:
        try:
            if digest(library.archive.resolve(row["path"]).read_bytes()) != row["hash"]:
                raise ValueError("checksum")
        except (OSError, ValueError):
            errors.append({"kind": "photo", "id": row["hash"], "error": "missing_or_corrupt"})
    return {
        "ok": database_check == "ok" and not foreign_keys and not errors,
        "database_integrity": database_check,
        "foreign_key_errors": len(foreign_keys),
        "originals_checked": len(originals),
        "streams_checked": len(streams),
        "photos_checked": len(photo_blobs),
        "failed_jobs": failures,
        "errors": errors,
    }
