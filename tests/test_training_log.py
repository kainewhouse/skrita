"""Stored-only training log/year calendar, including nulls and local date edges."""

import json
from datetime import UTC, datetime
from zoneinfo import ZoneInfoNotFoundError

import pytest

from skrita.training import TrainingSettingsInput
from skrita.training_log import TrainingLogService
from skrita.training_store import TrainingStore


def seed(library, entries):
    with library.db.transaction() as c:
        c.execute(
            "INSERT OR IGNORE INTO imports(hash,original_path,format,byte_count,created_at) "
            "VALUES ('synthetic','originals/synthetic.gpx','gpx',1,'2026-01-01T00:00:00+00:00')"
        )
        for index, entry in enumerate(entries):
            metrics = {
                name: {"value": entry.get(key, default)}
                for name, key, default in (
                    ("distance_m", "distance", 1000.0),
                    ("moving_time_s", "moving", 300.0),
                    ("elapsed_s", "elapsed", 400.0),
                )
            }
            c.execute(
                """INSERT INTO activities(id,import_hash,session_index,name,sport,start,
                stream_path,stream_hash,parser_version,analysis_version,analysis_json,
                deleted_at,created_at) VALUES (?,'synthetic',?,?,?,?,
                'streams/synthetic.json.gz','synthetic','test','test',?,?,
                '2026-01-01T00:00:00+00:00')""",
                (
                    entry["id"],
                    index,
                    f"Synthetic {entry['id']}",
                    entry.get("sport", "running"),
                    entry.get("start", "2026-03-08T12:00:00+00:00"),
                    None if entry.get("pending") else json.dumps({"metrics": metrics}),
                    "2026-01-01" if entry.get("deleted") else None,
                ),
            )


def effort(library, activity_id, id_, *, target=1000, value=200, kind="distance", **flags):
    with library.db.transaction() as c:
        c.execute(
            """INSERT INTO best_efforts(id,activity_id,kind,target,value,start,end,
            eligible,excluded,method,analysis_version) VALUES (?,?,?,?,?,?,?, ?,?,'test','test')""",
            (
                id_,
                activity_id,
                kind,
                target,
                value,
                flags.get("start", "2026-03-08T12:00:00+00:00"),
                "2026-03-08T12:05:00+00:00",
                flags.get("eligible", 1),
                flags.get("excluded", 0),
            ),
        )


def days(log):
    return {day["date"]: day for week in log["weeks"] for day in week["days"]}


def test_empty_leap_year_calendar_and_complete_month_weeks(library):
    service = TrainingLogService(library)
    calendar = service.calendar(2024, "UTC")
    assert len(calendar["months"]) == 12
    assert sum(len(month["days"]) for month in calendar["months"]) == 366
    assert calendar["months"][1]["days"][-1]["date"] == "2024-02-29"
    assert calendar["totals"]["count"] == calendar["totals"]["duration_s"] == 0
    assert not any(calendar["totals"]["missing"].values())
    assert calendar["tag_filter_available"] is False
    log = service.log(2024, 2, "UTC")
    assert log["start"] == "2024-02-01" and log["end"] == "2024-02-29"
    assert log["weeks"][0]["start"] == "2024-01-29"
    assert log["weeks"][-1]["end"] == "2024-03-03"
    assert all(len(week["days"]) == 7 for week in log["weeks"])
    assert sum(day["in_month"] for day in days(log).values()) == 29
    assert all(week["totals_scope"] == "full_week" for week in log["weeks"])
    assert service.log(2, 1, "UTC")["weeks"][0]["start"].startswith("0001-")
    assert service.calendar(9998, "UTC")["end"] == "9998-12-31"


def test_dst_local_start_day_and_annual_boundary(library):
    seed(
        library,
        [
            {"id": "prior-year", "start": "2026-01-01T06:30:00+00:00"},
            {"id": "spring-before-midnight", "start": "2026-03-08T06:30:00+00:00"},
            {"id": "spring-before-jump", "start": "2026-03-08T08:30:00+00:00"},
            {"id": "spring-after-jump", "start": "2026-03-08T09:30:00+00:00"},
            {"id": "fall-first", "start": "2026-11-01T07:30:00+00:00"},
            {"id": "fall-second", "start": "2026-11-01T08:30:00+00:00"},
            # A duration crossing midnight stays on its start date, without splitting.
            {"id": "overnight", "start": "2026-03-09T05:30:00+00:00", "moving": 7200},
        ],
    )
    service = TrainingLogService(library)
    spring = days(service.log(2026, 3, "America/Denver"))
    assert [row["id"] for row in spring["2026-03-07"]["activities"]] == ["spring-before-midnight"]
    assert [row["id"] for row in spring["2026-03-08"]["activities"]] == [
        "spring-before-jump",
        "spring-after-jump",
        "overnight",
    ]
    assert spring["2026-03-09"]["totals"]["count"] == 0
    fall = days(service.log(2026, 11, "America/Denver"))
    assert [row["id"] for row in fall["2026-11-01"]["activities"]] == [
        "fall-first",
        "fall-second",
    ]
    assert service.calendar(2026, "America/Denver")["totals"]["count"] == 6
    assert service.calendar(2026, "UTC")["totals"]["count"] == 7
    assert service.calendar(2025, "America/Denver")["totals"]["count"] == 1


def test_missing_zero_duration_fallback_and_deleted_undated(library):
    seed(
        library,
        [
            {"id": "zero", "distance": 0, "moving": 0, "elapsed": 200},
            {"id": "fallback", "distance": None, "moving": None, "elapsed": 600},
            {"id": "pending", "pending": True},
            {"id": "unknown", "start": None},
            {"id": "unknown-cycle", "start": None, "sport": "cycling"},
            {"id": "deleted", "deleted": True},
        ],
    )
    service = TrainingLogService(library)
    log = service.log(2026, 3, "UTC", "running")
    assert log["totals"] == {
        "count": 3,
        "distance_m": 0,
        "duration_s": 600,
        "moving_time_s": 0,
        "pr_count": 0,
        "missing": {"distance_m": 2, "duration_s": 1, "moving_time_s": 2},
    }
    assert log["pending_analysis_count"] == 1
    assert log["excluded_undated_count"] == 1
    entries = {row["id"]: row for row in days(log)["2026-03-08"]["activities"]}
    assert entries["zero"]["duration_s"] == 0
    assert entries["zero"]["duration_basis"] == "moving"
    assert entries["fallback"]["duration_s"] == 600
    assert entries["fallback"]["duration_basis"] == "elapsed"
    assert entries["pending"]["duration_s"] is None
    assert entries["pending"]["duration_basis"] is None
    calendar = service.calendar(2026, "UTC", "running")
    assert calendar["totals"] == log["totals"]
    assert sum(month["totals"]["count"] for month in calendar["months"]) == 3
    assert service.calendar(2026, "UTC")["excluded_undated_count"] == 2
    assert log["sports"] == [{"sport": "running", "count": 4}, {"sport": "cycling", "count": 1}]


def test_day_limit_is_bounded_and_totals_include_every_activity(library):
    seed(library, [{"id": name} for name in reversed("abcdefg")])
    service = TrainingLogService(library)
    log = service.log(2026, 3, "UTC", limit=2)
    day = days(log)["2026-03-08"]
    assert [entry["id"] for entry in day["activities"]] == ["a", "b"]
    assert day["truncated"] == 5 and day["totals"]["count"] == 7
    assert log["totals"]["distance_m"] == 7000
    assert sum(week["totals"]["count"] for week in log["weeks"]) == 7
    assert service.log(2026, 3, "UTC", "cycling")["totals"]["count"] == 0


def test_month_totals_exclude_adjacent_days_but_full_week_totals_include_them(library):
    seed(
        library,
        [
            {"id": "previous", "start": "2026-02-28T12:00:00+00:00"},
            {"id": "inside", "start": "2026-03-01T12:00:00+00:00"},
            {"id": "next", "start": "2026-04-01T12:00:00+00:00"},
        ],
    )
    log = TrainingLogService(library).log(2026, 3, "UTC")
    assert log["totals_scope"] == "month" and log["totals"]["count"] == 1
    assert log["weeks"][0]["totals"]["count"] == 2
    assert log["weeks"][-1]["totals"]["count"] == 1
    assert days(log)["2026-02-28"]["in_month"] is False
    assert days(log)["2026-04-01"]["in_month"] is False


def test_prs_rank_complete_library_and_honor_sports_ties_and_exclusions(library):
    seed(
        library,
        [
            {"id": "current"},
            {"id": "tied"},
            {"id": "older", "start": "2025-03-08T12:00:00+00:00"},
            {"id": "cycle", "sport": "cycling"},
            {"id": "excluded"},
            {"id": "ineligible"},
            {"id": "deleted", "deleted": True},
        ],
    )
    effort(library, "current", "distance-current", value=200)
    effort(library, "older", "distance-older", value=190)
    effort(library, "cycle", "distance-cycle", value=180)
    effort(library, "excluded", "distance-excluded", value=100, excluded=1)
    effort(library, "ineligible", "distance-ineligible", value=100, eligible=0)
    effort(library, "deleted", "distance-deleted", value=90)
    effort(library, "current", "a-power", target=60, kind="power", value=300)
    effort(library, "tied", "b-power", target=60, kind="power", value=300)
    effort(library, "older", "c-power", target=60, kind="power", value=299)
    service = TrainingLogService(library)
    calendar = service.calendar(2026, "UTC")
    assert calendar["pr_count_basis"] == "current_library"
    assert calendar["totals"]["pr_count"] == 2  # cycling distance + running power
    assert service.calendar(2026, "UTC", "running")["totals"]["pr_count"] == 1
    assert service.calendar(2025, "UTC", "running")["totals"]["pr_count"] == 1
    entries = days(service.log(2026, 3, "UTC"))["2026-03-08"]["activities"]
    counts = {entry["id"]: entry["pr_count"] for entry in entries}
    assert counts == {"current": 1, "tied": 0, "cycle": 1, "excluded": 0, "ineligible": 0}


def test_single_read_snapshot_and_no_stream_reads(library, monkeypatch):
    seed(library, [{"id": "a"}])
    service = TrainingLogService(library)

    def forbidden(*args, **kwargs):
        raise AssertionError("training calendar must not read recordings")

    monkeypatch.setattr(library.archive, "read_activity", forbidden)
    settings = TrainingStore._settings

    def concurrent_update(c):
        result = settings(c)  # establishes the SQLite read snapshot
        with library.db.transaction() as writer:
            writer.execute("UPDATE activities SET sport='cycling',name='Synthetic changed'")
        return result

    with monkeypatch.context() as patch:
        patch.setattr(TrainingStore, "_settings", staticmethod(concurrent_update))
        log = service.log(2026, 3, "UTC", "running")
    entry = days(log)["2026-03-08"]["activities"][0]
    assert entry["name"] == "Synthetic a" and entry["sport"] == "running"
    assert log["sports"] == [{"sport": "running", "count": 1}]
    assert service.calendar(2026, "UTC", "running")["totals"]["count"] == 0
    assert service.calendar(2026, "UTC", "cycling")["totals"]["count"] == 1


def test_default_timezone_uses_saved_training_setting(library):
    current = library.training.settings()
    library.training.update_settings(
        TrainingSettingsInput(
            expected_revision=current["revision"],
            plan=current["plan"] | {"timezone": "America/Denver"},
        )
    )
    seed(library, [{"id": "year-edge", "start": datetime(2026, 1, 1, 3, tzinfo=UTC).isoformat()}])
    result = TrainingLogService(library).calendar(2025)
    assert result["timezone"] == "America/Denver" and result["totals"]["count"] == 1


def test_invalid_requests_fail_before_reading(library, monkeypatch):
    service = TrainingLogService(library)

    def forbidden(*args, **kwargs):
        raise AssertionError("invalid ranges should not query the library")

    monkeypatch.setattr(service, "_read", forbidden)
    for year in (1, 9999):
        with pytest.raises(ValueError, match="year"):
            service.calendar(year)
        with pytest.raises(ValueError, match="year"):
            service.log(year, 1)
    for month in (0, 13):
        with pytest.raises(ValueError, match="month"):
            service.log(2026, month)
    for limit in (0, 101):
        with pytest.raises(ValueError, match="limit"):
            service.log(2026, 1, limit=limit)
    with pytest.raises(ZoneInfoNotFoundError):
        TrainingLogService(library).calendar(2026, "Mars/Base")
