"""Bounded, read-only views of selected Garmin device calendar data."""

import math
import zlib
from datetime import date, timedelta

from skrita.garmin_archive import unpack, window_start

GARMIN_TRENDS_VERSION = "1.0.0"

FIELDS = {
    "resting_heart_rate": ("daily-summaries", ("heartRate", "restingValue"), 20, 250),
    "body_battery": ("daily-summaries", ("bodyBattery", "latestValue"), 0, 100),
    "stress": ("daily-summaries", ("stress", "avgLevel"), 0, 100),
    "steps": ("daily-summaries", ("movement", "steps", "value"), 0, 200000),
    "sleep_seconds": ("sleep-summaries", ("sleepTimeSeconds",), 0, 86400),
    "sleep_score": ("sleep-summaries", ("sleepScores", "overall", "value"), 0, 100),
    "hrv": ("hrv-summaries", ("lastNightAvg",), 1, 500),
}


def _value(row, path, low, high):
    for key in path:
        if not isinstance(row, dict):
            return None
        row = row.get(key)
    if isinstance(row, bool) or not isinstance(row, (float, int)):
        return None
    return row if math.isfinite(row) and low <= row <= high else None


def garmin_trends(db, end: date) -> dict:
    start = end - timedelta(days=27)
    first = start - timedelta(days=28)
    keys = []
    window = window_start(first)
    while window <= end:
        keys.append(window.isoformat())
        window += timedelta(days=28)
    days = {(first + timedelta(days=i)).isoformat(): {} for i in range(56)}
    names = ("daily-summaries", "sleep-summaries", "hrv-summaries")
    freshness = {}
    with db.connect() as conn:
        conn.execute("BEGIN")
        try:
            rows = conn.execute(
                f"SELECT dataset,key,status,fetched_at,payload FROM garmin_data WHERE dataset IN (?,?,?) AND key IN ({','.join('?' for _ in keys)})",
                (*names, *keys),
            ).fetchall()
            for row in rows:
                if row["status"] != 200 or row["payload"] is None:
                    continue
                try:
                    body = unpack(row["payload"])
                except (ValueError, OSError, EOFError, zlib.error):
                    continue
                dataset = row["dataset"]
                freshness[dataset] = max(freshness.get(dataset, ""), row["fetched_at"])
                if dataset == "daily-summaries":
                    records = body.get("data", []) if isinstance(body, dict) else []
                elif dataset == "hrv-summaries":
                    records = body.get("hrvSummaries", []) if isinstance(body, dict) else []
                else:
                    records = body
                if not isinstance(records, list):
                    continue
                for record in records:
                    if not isinstance(record, dict):
                        continue
                    day = record.get("calendarDate")
                    if not isinstance(day, str) or day not in days:
                        continue
                    for name, (source, path, low, high) in FIELDS.items():
                        if source == dataset:
                            value = _value(record, path, low, high)
                            if value is not None:
                                days[day][name] = value
        finally:
            conn.rollback()
    metrics = {}
    for name in FIELDS:
        current = [days[(start + timedelta(days=i)).isoformat()].get(name) for i in range(28)]
        previous = [days[(first + timedelta(days=i)).isoformat()].get(name) for i in range(28)]
        present = [v for v in current if v is not None]
        prior = [v for v in previous if v is not None]
        metrics[name] = {
            "values": current,
            "count": len(present),
            "mean": sum(present) / len(present) if present else None,
            "previous_count": len(prior),
            "previous_mean": sum(prior) / len(prior) if prior else None,
        }
    return {
        "version": GARMIN_TRENDS_VERSION,
        "start": start.isoformat(),
        "end": end.isoformat(),
        "metrics": metrics,
        "fetched_at": freshness,
    }
