from conftest import gpx_bytes, track

from skrita.worker import Worker


def test_import_reimport_processing_routes_segments_records(library):
    data = gpx_bytes()
    first = library.submit(data, "ride.gpx")
    assert library.submit(data, "renamed.gpx")["job_id"] == first["job_id"]
    worker = Worker(library)
    assert worker.drain() == 3  # decode, general analysis, independent training calculation
    activities = library.list_activities()
    assert len(activities) == 1
    assert activities[0]["analysis"]["metrics"]["distance_m"]["value"] > 1499
    assert library.records()
    library.submit(gpx_bytes(track(step_s=2, shift_s=86400)), "slower.gpx")
    worker.drain()
    segment = library.create_segment(activities[0]["id"], 40, 120, "Test segment")
    worker.drain()
    with library.db.connect() as c:
        assert c.execute("SELECT count(*) FROM routes").fetchone()[0] == 1
        assert c.execute("SELECT count(*) FROM route_members").fetchone()[0] == 2
        assert c.execute("SELECT count(*) FROM segment_efforts").fetchone()[0] == 2
        assert c.execute("SELECT count(*) FROM jobs WHERE status='failed'").fetchone()[0] == 0
    assert segment["version"] == 1
    library.rebuild()
    worker.drain()
    with library.db.connect() as c:
        assert c.execute("SELECT count(*) FROM segment_efforts").fetchone()[0] == 2


def test_failure_retains_original_and_tombstone_prevents_resurrection(library):
    submitted = library.submit(b"bad XML", "broken.gpx")
    Worker(library).drain()
    with library.db.connect() as c:
        row = c.execute(
            "SELECT * FROM imports WHERE hash=?", (submitted["import_hash"],)
        ).fetchone()
        assert row["status"] == "failed"
        assert library.archive.resolve(row["original_path"]).read_bytes() == b"bad XML"
    library.submit(gpx_bytes(), "ride.gpx")
    Worker(library).drain()
    id_ = library.list_activities()[0]["id"]
    assert library.delete_activity(id_)
    library.submit(gpx_bytes(), "ride.gpx")
    library.rebuild()
    Worker(library).drain()
    assert library.list_activities() == []
    assert library.records() == []
