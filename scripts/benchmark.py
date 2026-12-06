"""Reproducible synthetic benchmark. Run with .venv/bin/python scripts/benchmark.py."""

import json
import platform
import tempfile
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

from not_strava.config import Settings
from not_strava.library import Library
from not_strava.worker import Worker


def recording(day: int) -> bytes:
    start = datetime(2026, 1, day, tzinfo=UTC)
    points = [
        f'<trkpt lat="40" lon="{-105 + index * 0.00003}"><time>{(start + timedelta(seconds=index)).isoformat()}</time><extensions><power>200</power><hr>140</hr></extensions></trkpt>'
        for index in range(7201)
    ]
    return (
        f"<gpx><trk><name>Two-hour synthetic ride</name><type>cycling</type><trkseg>{''.join(points)}</trkseg></trk></gpx>"
    ).encode()


def main():
    result = {
        "python": platform.python_version(),
        "platform": platform.platform(),
        "samples_per_activity": 7201,
        "data": "synthetic",
    }
    with tempfile.TemporaryDirectory(prefix="not-strava-benchmark-") as temporary:
        library = Library(Settings(Path(temporary)))
        worker = Worker(library)
        started = time.perf_counter()
        library.submit(recording(1), "first.gpx")
        worker.drain()
        result["first_import_seconds"] = round(time.perf_counter() - started, 3)
        activity = library.list_activities()[0]
        started = time.perf_counter()
        library.create_segment(activity["id"], 100, 1100, "Synthetic segment")
        worker.drain()
        result["segment_backfill_seconds"] = round(time.perf_counter() - started, 3)
        started = time.perf_counter()
        library.submit(recording(2), "repeat.gpx")
        worker.drain()
        result["repeat_import_with_matching_seconds"] = round(time.perf_counter() - started, 3)
        with library.db.connect() as c:
            result["failed_jobs"] = c.execute(
                "SELECT count(*) FROM jobs WHERE status='failed'"
            ).fetchone()[0]
            result["route_groups"] = c.execute("SELECT count(*) FROM routes").fetchone()[0]
            result["segment_efforts"] = c.execute(
                "SELECT count(*) FROM segment_efforts"
            ).fetchone()[0]
        assert (
            result["failed_jobs"] == 0
            and result["route_groups"] == 1
            and result["segment_efforts"] == 2
        )
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
