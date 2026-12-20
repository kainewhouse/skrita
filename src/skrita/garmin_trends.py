"""Bounded, read-only views of selected Garmin device calendar data."""

import calendar
import math
import zlib
from datetime import date, timedelta

from skrita.garmin_archive import unpack, window_start

GARMIN_TRENDS_VERSION = "1.1.0"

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


def shift_months(day, count):
    index = day.year * 12 + day.month - 1 + count
    year, month = divmod(index, 12)
    if year < 1 or year > 9999:
        raise ValueError("Date is outside the supported range")
    return date(year, month + 1, min(day.day, calendar.monthrange(year, month + 1)[1]))


def garmin_trends(db, end: date, span: str = "28d") -> dict:
    if span not in {"28d", "1mo", "3mo", "1yr", "3yr", "all"}:
        raise ValueError("Unknown Garmin trends range")
    months = {"1mo": 1, "3mo": 3, "1yr": 12, "3yr": 36}
    if span == "28d":
        start = end - timedelta(days=27)
    elif span == "all":
        start = date(1, 1, 1)
    else:
        start = shift_months(end, -months[span]) + timedelta(days=1)
    first = start - timedelta(days=(end - start).days + 1) if span != "all" else start
    names = ("daily-summaries", "sleep-summaries", "hrv-summaries")
    freshness, days = {}, {}
    with db.connect() as conn:
        conn.execute("BEGIN")
        try:
            rows = conn.execute(
                "SELECT dataset,key,status,fetched_at,payload FROM garmin_data "
                "WHERE dataset IN (?,?,?) AND key>=? AND key<=?",
                (
                    *names,
                    window_start(first).isoformat() if span != "all" else "0001-01-01",
                    end.isoformat(),
                ),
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
                    raw = record.get("calendarDate")
                    try:
                        day = date.fromisoformat(raw)
                    except (ValueError, TypeError):
                        continue
                    if not first <= day <= end:
                        continue
                    for name, (source, path, low, high) in FIELDS.items():
                        if source == dataset:
                            value = _value(record, path, low, high)
                            if value is not None:
                                days.setdefault(day, {})[name] = value
        finally:
            conn.rollback()
    if span == "all":
        start = min(days, default=end)
    length = (end - start).days + 1
    granularity = "day" if span in {"28d", "1mo"} else "week" if span in {"3mo", "1yr"} else "month"
    if span == "all" and length > 365 * 5:
        granularity = "year" if length > 365 * 15 else "quarter"
    buckets = []
    cursor = start
    while cursor <= end:
        if granularity == "day":
            next_day = cursor + timedelta(days=1)
        elif granularity == "week":
            next_day = cursor + timedelta(days=7)
        else:
            step = {"month": 1, "quarter": 3, "year": 12}[granularity]
            next_day = shift_months(cursor.replace(day=1), step)
        stop = min(end, next_day - timedelta(days=1))
        buckets.append((cursor, stop))
        cursor = next_day
    metrics = {}
    for name in FIELDS:
        current = [
            (day, row[name]) for day, row in days.items() if start <= day <= end and name in row
        ]
        prior = [row[name] for day, row in days.items() if first <= day < start and name in row]
        values = []
        counts = []
        for begin, stop in buckets:
            observed = [value for day, value in current if begin <= day <= stop]
            counts.append(len(observed))
            values.append(sum(observed) / len(observed) if observed else None)
        metrics[name] = {
            "values": values,
            "bucket_counts": counts,
            "count": len(current),
            "mean": sum(value for _, value in current) / len(current) if current else None,
            "previous_count": len(prior),
            "previous_mean": sum(prior) / len(prior) if prior else None,
        }
    return {
        "version": GARMIN_TRENDS_VERSION,
        "span": span,
        "granularity": granularity,
        "start": start.isoformat(),
        "end": end.isoformat(),
        "day_count": length,
        "bucket_starts": [a.isoformat() for a, _ in buckets],
        "bucket_ends": [b.isoformat() for _, b in buckets],
        "metrics": metrics,
        "fetched_at": freshness,
    }
