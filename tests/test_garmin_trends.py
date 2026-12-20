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
    assert result["version"] == "1.0.0"
    hr = result["metrics"]["resting_heart_rate"]
    assert hr["values"][-1] == 52 and hr["count"] == 1
    assert hr["previous_mean"] == 60 and hr["previous_count"] == 1
    assert result["metrics"]["steps"]["count"] == 0
    assert result["metrics"]["sleep_score"]["values"][-1] == 81
    assert result["metrics"]["hrv"]["count"] == 0
    assert "private" not in json.dumps(result)
