"""Deterministic fictional recordings. Never represents the user's real activity."""

from datetime import UTC, date, datetime, timedelta
from math import cos, radians, sin

from skrita.library import Library
from skrita.power import FtpProfile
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
    library.power.set_ftp(FtpProfile(effective_from=date(2026, 1, 1), ftp_w=220))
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


# Fictional multi-sport history for Home cards: (sport, speed m/s, minutes, base HR).
_HOME_SPORTS = (
    ("running", 3.0, 50, 150),
    ("cycling", 7.0, 90, 138),
    ("hiking", 1.3, 120, 118),
    ("cross_country_skiing", 3.5, 70, 155),
)


def home_recording(index: int, start: datetime, sport: str, speed: float, minutes: int, hr: int):
    """A synthetic GPX with 10-second samples, a rolling climb and varying heart rate."""
    points = []
    for step in range(minutes * 6 + 1):
        x = step * 10 * speed
        lat, lon = 39.5 + index * 0.001, -105.5 + x / (111195 * cos(radians(39.5)))
        elevation = 2000 + 40 * sin(step / 30) + step * 0.2
        beat = hr + 15 * sin(step / 25 + index) + (step % 7)
        time = (start + timedelta(seconds=step * 10)).isoformat()
        points.append(
            f'<trkpt lat="{lat:.7f}" lon="{lon:.7f}"><ele>{elevation:.1f}</ele><time>{time}</time>'
            f"<extensions><hr>{beat:.0f}</hr></extensions></trkpt>"
        )
    title = f"Fictional {sport.replace('_', ' ')} {index + 1}"
    return (
        f'<gpx version="1.1" xmlns="http://www.topografix.com/GPX/1/1"><trk><name>{title}</name>'
        f"<type>{sport}</type><trkseg>{''.join(points)}</trkseg></trk></gpx>"
    ).encode()


def seed_home(library: Library, end: date, weeks: int = 16) -> dict:
    """Seed an EMPTY library with a deterministic fictional history ending on ``end``.

    Used only for synthetic Home fixtures and tests. One week is deliberately left
    empty so the streak card has a break."""
    with library.db.connect() as c:
        if c.execute("SELECT count(*) FROM imports").fetchone()[0]:
            raise ValueError("Home demo requires an empty library; use a separate --data-dir")
    library.training.update_settings(
        TrainingSettingsInput(
            expected_revision=0,
            plan=TrainingPlan(
                timezone="America/Denver",
                profiles=[{"effective_from": "2020-01-01", "resting_bpm": 55, "maximum_bpm": 190}],
            ),
        )
    )
    first_monday = end - timedelta(days=end.weekday() + 7 * (weeks - 1))
    index = 0
    for week in range(weeks):
        if week == 4:
            continue  # a rest week breaks the streak
        for slot, weekday in enumerate((1, 3, 5, 6)[: 2 + (week % 3)]):
            day = first_monday + timedelta(days=7 * week + weekday)
            if day > end:
                continue
            sport, speed, minutes, hr = _HOME_SPORTS[(week + slot) % len(_HOME_SPORTS)]
            minutes += 10 * ((week * 3 + slot) % 4)
            # 14:00 UTC is a Denver morning in both standard and daylight time.
            start = datetime(day.year, day.month, day.day, 14, tzinfo=UTC)
            data = home_recording(index, start, sport, speed + 0.1 * (week % 3), minutes, hr)
            library.submit(data, f"home-{index}.gpx", provider="demo")
            index += 1
    Worker(library).drain()
    return {"activities": index, "data": "synthetic"}
