"""Seed a new synthetic Garmin test library, without credentials or network calls."""

import argparse
import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from skrita.config import Settings
from skrita.demo import home_recording, seed
from skrita.discovery import scan
from skrita.garmin_archive import BY_NAME, GarminArchive, window_start
from skrita.library import Library
from skrita.worker import Worker


def make_demo(root: Path, end: date, tour: bool = False):
    root.mkdir(parents=True, exist_ok=False)
    library = Library(Settings(root))
    seed(library)
    archive = GarminArchive(library)
    with library.db.transaction() as c:
        row = c.execute("SELECT import_hash FROM activities ORDER BY start DESC LIMIT 1").fetchone()
        c.execute(
            "INSERT INTO sources VALUES('garmin','personal','fiction',?,?)",
            (row[0], end.isoformat()),
        )
        c.execute(
            "INSERT INTO provider_summaries VALUES('garmin','personal','fiction',?,?)",
            (json.dumps({"activityType": {"typeKey": "mountain_biking"}}), end.isoformat()),
        )
    archive._store(
        BY_NAME["activity"],
        "fiction",
        200,
        json.dumps(
            {
                "summaryDTO": {
                    "grit": 38.4,
                    "avgFlow": 4.7,
                    "trainingEffect": 3.6,
                    "anaerobicTrainingEffect": 1.4,
                    "trainingEffectLabel": "TEMPO",
                    "activityTrainingLoad": 98,
                    "beginPotentialStamina": 95,
                    "endPotentialStamina": 73,
                    "averageTemperature": 16.2,
                    "leftBalance": 49.6,
                    "rightBalance": 50.4,
                    "normalizedPower": 219,
                }
            }
        ).encode(),
    )
    windows = {}
    for i in range(56):
        day = end - timedelta(days=i)
        data = windows.setdefault(window_start(day).isoformat(), [])
        if i in (3, 8, 23):
            continue
        data.append(
            {
                "calendarDate": day.isoformat(),
                "heartRate": {"restingValue": 49 + (i * 13) % 9},
                "movement": {"steps": {"value": 7700 + (i * 577) % 4900}},
                "stress": {"avgLevel": 17 + (i * 7) % 31},
                "bodyBattery": {"latestValue": 40 + (i * 3) % 49},
            }
        )
    for start, days in windows.items():
        archive._store(BY_NAME["daily-summaries"], start, 200, json.dumps({"data": days}).encode())
    if tour:
        track = home_recording(
            0, datetime(2026, 1, 6, 14, tzinfo=UTC), "alpine_skiing", 2, 150, 136
        )
        library.submit(
            track.replace(b"Fictional alpine skiing 1", b"Ridge tour"),
            "ridge.gpx",
            provider="garmin",
            account="personal",
            external_id="tour",
        )
        with library.db.transaction() as c:
            c.execute(
                "INSERT INTO provider_summaries VALUES('garmin','personal','tour',?,?)",
                (json.dumps({"activityType": {"typeKey": "backcountry_skiing"}}), end.isoformat()),
            )
        Worker(library).drain()
    scan(root, workers=1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--end", type=date.fromisoformat, required=True)
    parser.add_argument("--tour", action="store_true", help="Add a fictional backcountry ski day")
    args = parser.parse_args()
    make_demo(args.root, args.end, args.tour)
