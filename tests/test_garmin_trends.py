import gzip
import json
from datetime import date, timedelta

from skrita.garmin_archive import window_start
from skrita.garmin_trends import garmin_trends


def test_trends_select_fields_and_preserve_missing_days(library):
    end = date(2026, 12, 19)
    prev = end - timedelta(days=28)
    with library.db.connect() as db:
        for day, value in [(end, 52), (prev, 60)]:
            data = {
                "data": [
                    {
                        "calendarDate": day.isoformat(),
                        "heartRate": {"restingValue": value},
                        "movement": {"steps": {"value": True}},
                        "private": "ignored",
                    }
                ]
            }
            db.execute(
                "INSERT INTO garmin_data VALUES (?,?,?,?,?,?)",
                (
                    "daily-summaries",
                    window_start(day).isoformat(),
                    200,
                    gzip.compress(json.dumps(data).encode()),
                    "2026-12-20",
                    1,
                ),
            )
        db.execute(
            "INSERT INTO garmin_data VALUES (?,?,?,?,?,?)",
            (
                "sleep-summaries",
                window_start(end).isoformat(),
                200,
                gzip.compress(
                    json.dumps(
                        [
                            {
                                "calendarDate": end.isoformat(),
                                "sleepTimeSeconds": 25200,
                                "sleepScores": {"overall": {"value": 81}},
                            }
                        ]
                    ).encode()
                ),
                "2026-12-20",
                1,
            ),
        )
        db.execute(
            "INSERT INTO garmin_data VALUES (?,?,?,?,?,?)",
            (
                "hrv-summaries",
                window_start(end).isoformat(),
                500,
                gzip.compress(b"{}"),
                "2026-12-20",
                1,
            ),
        )
    result = garmin_trends(library.db, end)
    assert result["version"] == "1.1.0"
    hr = result["metrics"]["resting_heart_rate"]
    assert hr["values"][-1] == 52 and hr["count"] == 1
    assert hr["previous_mean"] == 60 and hr["previous_count"] == 1
    assert result["metrics"]["steps"]["count"] == 0
    assert result["metrics"]["sleep_score"]["values"][-1] == 81
    assert result["metrics"]["hrv"]["count"] == 0
    assert "private" not in json.dumps(result)


def test_range_buckets_preserve_missing_and_day_weighting(library):
    end = date(2026, 12, 19)
    records = [
        {
            "calendarDate": (end - timedelta(days=i)).isoformat(),
            "heartRate": {"restingValue": value},
        }
        for i, value in [(0, 40), (1, 50), (14, 90)]
    ]
    with library.db.connect() as db:
        for key in {window_start(date.fromisoformat(r["calendarDate"])) for r in records}:
            rows = [
                r for r in records if window_start(date.fromisoformat(r["calendarDate"])) == key
            ]
            db.execute(
                "INSERT INTO garmin_data VALUES (?,?,?,?,?,?)",
                (
                    "daily-summaries",
                    key.isoformat(),
                    200,
                    gzip.compress(json.dumps({"data": rows}).encode()),
                    "2026-12-20",
                    1,
                ),
            )
    result = garmin_trends(library.db, end, "3mo")
    hr = result["metrics"]["resting_heart_rate"]
    assert result["granularity"] == "week"
    assert hr["count"] == 3 and hr["mean"] == 60
    assert len(result["bucket_starts"]) == len(hr["values"])
    assert None in hr["values"] and sum(hr["bucket_counts"]) == 3
    alltime = garmin_trends(library.db, end, "all")
    assert alltime["start"] == (end - timedelta(days=14)).isoformat()
    assert alltime["metrics"]["resting_heart_rate"]["previous_mean"] is None
    assert garmin_trends(library.db, end, "1mo")["day_count"] == 30
