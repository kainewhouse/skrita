"""Seed a new synthetic Garmin test library, without credentials or network calls."""

import argparse
import json
from datetime import UTC, date, datetime, timedelta
from math import sin
from pathlib import Path

from garmin_fit_sdk import Encoder, Profile

from skrita.config import Settings
from skrita.demo import seed
from skrita.discovery import scan
from skrita.garmin_archive import BY_NAME, GarminArchive, window_start
from skrita.library import Library
from skrita.worker import Worker


def ski_tour() -> bytes:
    """An unnamed FIT session, including the broad sport and the watch's subtype."""
    encoder = Encoder()
    start = datetime(2026, 1, 6, 14, tzinfo=UTC)
    messages = Profile["mesg_num"]
    encoder.on_mesg(
        messages["FILE_ID"],
        {"type": "activity", "manufacturer": "development", "product": 1, "time_created": start},
    )
    encoder.on_mesg(
        messages["EVENT"], {"timestamp": start, "event": "timer", "event_type": "start"}
    )
    for i in range(901):
        encoder.on_mesg(
            messages["RECORD"],
            {
                "timestamp": start + timedelta(seconds=i * 10),
                "position_lat": int(39.5 / 180 * 2**31),
                "position_long": int((-105.5 + i * 0.00023) / 180 * 2**31),
                "distance": i * 20,
                "enhanced_altitude": 2000 + 40 * sin(i / 30) + i * 0.2,
                "heart_rate": 135 + i % 10,
            },
        )
    end = start + timedelta(seconds=9000)
    encoder.on_mesg(
        messages["EVENT"], {"timestamp": end, "event": "timer", "event_type": "stop_all"}
    )
    encoder.on_mesg(
        messages["SESSION"],
        {
            "start_time": start,
            "timestamp": end,
            "sport": "alpine_skiing",
            "sub_sport": "backcountry",
            "total_elapsed_time": 9000,
            "total_timer_time": 9000,
            "total_distance": 18000,
        },
    )
    return bytes(encoder.close())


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
    for i in range(365 * 6):
        day = end - timedelta(days=i)
        data = windows.setdefault(window_start(day).isoformat(), [])
        if i in (3, 8, 23) or 420 <= i <= 520:
            continue
        data.append(
            {
                "calendarDate": day.isoformat(),
                "heartRate": {"restingValue": 49 + (i * 13) % 9 + round(4 * sin(i / 55))},
                "movement": {"steps": {"value": 7700 + (i * 577) % 4900}},
                "stress": {"avgLevel": 17 + (i * 7) % 31},
                "bodyBattery": {"latestValue": 40 + (i * 3) % 49},
            }
        )
    for start, days in windows.items():
        archive._store(BY_NAME["daily-summaries"], start, 200, json.dumps({"data": days}).encode())
        hrv = [
            {"calendarDate": d["calendarDate"], "lastNightAvg": 48 + i % 13}
            for i, d in enumerate(days)
        ]
        archive._store(
            BY_NAME["hrv-summaries"], start, 200, json.dumps({"hrvSummaries": hrv}).encode()
        )
    if tour:
        library.submit(
            ski_tour(),
            "ridge.fit",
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
