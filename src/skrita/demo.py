"""Deterministic fictional recordings. Never represents the user's real activity."""

from datetime import UTC, datetime, timedelta
from math import cos, radians, sin

from skrita.library import Library
from skrita.training import TrainingPlan, TrainingSettingsInput
from skrita.worker import Worker


def recording(day: int, interval_s: float = 1.0) -> bytes:
    start = datetime(2026, 1, day, 15, tzinfo=UTC)
    points = []
    for index in range(601):
        x, y = index * 5, 100 * sin(index / 50)
        lat, lon = 40 + y / 111195, -105 + x / (111195 * cos(radians(40)))
        time = (start + timedelta(seconds=index * interval_s)).isoformat()
        points.append(
            f'<trkpt lat="{lat}" lon="{lon}"><ele>{1600 + index / 10}</ele><time>{time}</time>'
            f"<extensions><hr>{140 + index % 10}</hr><power>{180 + index % 30}</power><cad>85</cad></extensions></trkpt>"
        )
    return (
        f'<gpx version="1.1" xmlns="http://www.topografix.com/GPX/1/1"><trk><name>Demo ride {day} — synthetic</name>'
        f"<type>cycling</type><trkseg>{''.join(points)}</trkseg></trk></gpx>"
    ).encode()


def seed(library: Library) -> dict:
    with library.db.connect() as c:
        count = c.execute("SELECT count(*) FROM imports").fetchone()[0]
    if count:
        raise ValueError("Demo requires an empty library; use a separate --data-dir")
    # Fictional inputs only; never apply these values to a personal library.
    library.training.update_settings(
        TrainingSettingsInput(
            expected_revision=0,
            plan=TrainingPlan(
                timezone="America/Denver",
                profiles=[{"effective_from": "2026-01-01", "resting_bpm": 60, "maximum_bpm": 190}],
            ),
        )
    )
    for day, interval in ((1, 1.0), (3, 1.1), (5, 0.95)):
        library.submit(recording(day, interval), f"demo-{day}.gpx", provider="demo")
    worker = Worker(library)
    worker.drain()
    first = library.list_activities()[-1]
    segment = library.create_segment(first["id"], 100, 300, "Demo middle section")
    worker.drain()
    return {
        "activities": len(library.list_activities()),
        "segment_id": segment["id"],
        "data": "synthetic",
    }
