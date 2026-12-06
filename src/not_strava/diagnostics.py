from not_strava.library import Library
from not_strava.storage import digest


def inspect_library(library: Library) -> dict:
    """Read-only integrity audit. Returns IDs and error categories, never raw tracks."""
    errors = []
    with library.db.connect() as c:
        database_check = c.execute("PRAGMA integrity_check").fetchone()[0]
        foreign_keys = c.execute("PRAGMA foreign_key_check").fetchall()
        originals = c.execute("SELECT hash,original_path FROM imports").fetchall()
        streams = c.execute("""SELECT id,stream_path,stream_hash FROM activities
            UNION SELECT activity_id AS id,stream_path,stream_hash FROM canonical_revisions""").fetchall()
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
    return {
        "ok": database_check == "ok" and not foreign_keys and not errors,
        "database_integrity": database_check,
        "foreign_key_errors": len(foreign_keys),
        "originals_checked": len(originals),
        "streams_checked": len(streams),
        "failed_jobs": failures,
        "errors": errors,
    }
