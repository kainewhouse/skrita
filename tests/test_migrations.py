import sqlite3
from importlib.resources import files

from conftest import gpx_bytes

from not_strava.config import Settings
from not_strava.library import Library, stable_id
from not_strava.parsers import parse
from not_strava.storage import Archive


def test_existing_schema_three_upgrades_with_original_stream_history(tmp_path):
    settings = Settings(tmp_path / "old-library")
    settings.initialize()
    archive = Archive(settings.data_dir)
    data = gpx_bytes()
    hash_, original_path = archive.original(data, ".gpx")
    activity = parse(data, "old.gpx")[0]
    stream_hash, stream_path = archive.canonical(activity)
    id_ = stable_id(f"activity:{hash_}:0")
    with sqlite3.connect(settings.db_path) as c:
        c.execute("CREATE TABLE schema_migrations(version INTEGER PRIMARY KEY)")
        for version, name in enumerate(
            ("001_initial.sql", "002_job_reruns.sql", "003_durable_reviews.sql"), 1
        ):
            c.executescript(files("not_strava").joinpath("migrations", name).read_text())
            c.execute("INSERT INTO schema_migrations VALUES (?)", (version,))
        c.execute(
            "INSERT INTO imports VALUES (?,?,?,?,?,'ready',NULL)",
            (hash_, original_path, "gpx", len(data), "2026-01-01"),
        )
        c.execute(
            """INSERT INTO activities(id,import_hash,session_index,name,sport,start,end,
            stream_path,stream_hash,parser_version,created_at) VALUES (?,?,0,?,?,?,?,?,?,?,?)""",
            (
                id_,
                hash_,
                activity.name,
                activity.sport,
                activity.start.isoformat(),
                activity.end.isoformat(),
                stream_path,
                stream_hash,
                activity.parser_version,
                "2026-01-01",
            ),
        )
    upgraded = Library(settings)
    assert upgraded.activity(id_)[1] == activity
    assert upgraded.metadata(id_)["revision"] == 0
    history = upgraded.history(id_)
    assert len(history["canonical_revisions"]) == 1
    assert history["canonical_revisions"][0]["stream_hash"] == stream_hash
    with upgraded.db.connect() as c:
        assert c.execute("SELECT max(version) FROM schema_migrations").fetchone()[0] == 6
        identity = c.execute("SELECT id FROM library_identity").fetchone()[0]
    again = Library(settings)
    with again.db.connect() as c:
        assert c.execute("SELECT id FROM library_identity").fetchone()[0] == identity
        assert not c.execute("PRAGMA foreign_key_check").fetchall()
