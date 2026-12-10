"""Monthly training log and calendar year from stored results, method 1.0.0.

The whole activity belongs to its local start day. Duration uses stored moving
time, falling back to stored elapsed time, exactly as the Home log does. Totals
sum known values and separately count missing values; an empty day does not
establish that the imported history is complete. PRs are current-library rank-1
efforts, not historical achievements. No recordings or training loads are read.
"""

import json
from calendar import monthrange
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

from skrita.home import week_start
from skrita.training_store import TrainingStore

if TYPE_CHECKING:
    from skrita.library import Library

TRAINING_LOG_VERSION = "1.0.0"
DAY_ACTIVITY_LIMIT = 40
MAX_DAY_ACTIVITY_LIMIT = 100
METRICS = ("distance_m", "duration_s", "moving_time_s")


@dataclass(frozen=True, slots=True)
class LogActivity:
    id: str
    name: str
    sport: str
    start: datetime | None
    day: date | None
    distance_m: float | None
    moving_time_s: float | None
    elapsed_s: float | None
    pr_count: int
    pending_analysis: bool

    @property
    def duration_s(self) -> float | None:
        return self.moving_time_s if self.moving_time_s is not None else self.elapsed_s

    def describe(self) -> dict:
        basis = (
            "moving"
            if self.moving_time_s is not None
            else "elapsed"
            if self.elapsed_s is not None
            else None
        )
        return {
            "id": self.id,
            "name": self.name,
            "sport": self.sport,
            "start": self.start.isoformat() if self.start else None,
            "distance_m": self.distance_m,
            "duration_s": self.duration_s,
            "duration_basis": basis,
            "pr_count": self.pr_count,
        }


def totals(rows: list[LogActivity]) -> dict:
    result = {
        "count": len(rows),
        **dict.fromkeys(METRICS, 0.0),
        "pr_count": sum(row.pr_count for row in rows),
        "missing": dict.fromkeys(METRICS, 0),
    }
    for row in rows:
        for metric in METRICS:
            value = getattr(row, metric)
            if value is None:
                result["missing"][metric] += 1
            else:
                result[metric] += value
    return result


def _validate_year(year: int) -> None:
    if not 2 <= year <= 9998:
        raise ValueError("Choose a year between 2 and 9998")


def _month_window(year: int, month: int) -> tuple[date, date]:
    return date(year, month, 1), date(year, month, monthrange(year, month)[1])


class TrainingLogService:
    def __init__(self, library: "Library"):
        self.library = library

    def _read(self, timezone: str | None):
        if timezone:
            ZoneInfo(timezone)
        with self.library.db.connect() as c:
            c.execute("BEGIN")
            try:
                _, plan = TrainingStore._settings(c)
                name = timezone or plan.timezone
                zone = ZoneInfo(name)
                # Rank across the complete eligible library before filtering by
                # year/month, preserving the existing activity-list PR meaning.
                raw = c.execute(
                    """WITH ranked AS (
                    SELECT e.activity_id,
                        ROW_NUMBER() OVER (PARTITION BY a.sport,e.kind,e.target ORDER BY
                            CASE WHEN e.kind='power' THEN -e.value ELSE e.value END,
                            e.start,e.id) AS rank
                    FROM best_efforts e JOIN activities a ON a.id=e.activity_id
                    WHERE a.deleted_at IS NULL AND e.eligible=1 AND e.excluded=0
                ), prs AS (
                    SELECT activity_id,count(*) AS pr_count FROM ranked WHERE rank=1
                    GROUP BY activity_id
                )
                SELECT a.id,a.name,a.sport,a.start,a.analysis_json IS NULL AS pending_analysis,
                    json_extract(a.analysis_json,'$.metrics.distance_m.value',
                        '$.metrics.moving_time_s.value','$.metrics.elapsed_s.value') AS metrics,
                    coalesce(prs.pr_count,0) AS pr_count
                FROM activities a LEFT JOIN prs ON prs.activity_id=a.id
                WHERE a.deleted_at IS NULL"""
                ).fetchall()
            finally:
                c.rollback()
        rows = []
        for row in raw:
            start = datetime.fromisoformat(row["start"]) if row["start"] else None
            distance, moving, elapsed = (
                json.loads(row["metrics"]) if row["metrics"] else (None, None, None)
            )
            rows.append(
                LogActivity(
                    id=row["id"],
                    name=row["name"],
                    sport=row["sport"],
                    start=start,
                    day=start.astimezone(zone).date() if start else None,
                    distance_m=distance,
                    moving_time_s=moving,
                    elapsed_s=elapsed,
                    pr_count=row["pr_count"],
                    pending_analysis=bool(row["pending_analysis"]),
                )
            )
        return name, rows

    @staticmethod
    def _common(name, year, sport, all_rows, selected, start, end):
        inside = [row for row in selected if row.day and start <= row.day <= end]
        sports = Counter(row.sport for row in all_rows)
        return {
            "version": TRAINING_LOG_VERSION,
            "timezone": name,
            "year": year,
            "sport": sport,
            "week_start": "monday",
            "start": start.isoformat(),
            "end": end.isoformat(),
            "duration_basis": "moving_else_elapsed",
            "pr_count_basis": "current_library",
            "tag_filter_available": False,
            "sports": [
                {"sport": key, "count": count}
                for key, count in sorted(sports.items(), key=lambda item: (-item[1], item[0]))
            ],
            "excluded_undated_count": sum(row.day is None for row in selected),
            "pending_analysis_count": sum(row.pending_analysis for row in inside),
            "totals": totals(inside),
        }

    def log(
        self,
        year: int,
        month: int,
        timezone: str | None = None,
        sport: str | None = None,
        limit: int = DAY_ACTIVITY_LIMIT,
    ) -> dict:
        _validate_year(year)
        if not 1 <= month <= 12:
            raise ValueError("Choose a month between 1 and 12")
        if not 1 <= limit <= MAX_DAY_ACTIVITY_LIMIT:
            raise ValueError(f"Activity limit must be between 1 and {MAX_DAY_ACTIVITY_LIMIT}")
        start, end = _month_window(year, month)
        name, all_rows = self._read(timezone)
        selected = [row for row in all_rows if sport is None or row.sport == sport]
        by_day = defaultdict(list)
        for row in selected:
            if row.day is not None:
                by_day[row.day].append(row)
        weeks = []
        cursor = week_start(start)
        while cursor <= end:
            days, week_rows = [], []
            for offset in range(7):
                day = cursor + timedelta(days=offset)
                rows = sorted(by_day[day], key=lambda row: (row.start.astimezone(UTC), row.id))
                week_rows.extend(rows)
                days.append(
                    {
                        "date": day.isoformat(),
                        "in_month": start <= day <= end,
                        "totals": totals(rows),
                        "activities": [row.describe() for row in rows[:limit]],
                        "truncated": max(0, len(rows) - limit),
                    }
                )
            weeks.append(
                {
                    "start": cursor.isoformat(),
                    "end": (cursor + timedelta(days=6)).isoformat(),
                    "totals_scope": "full_week",
                    "totals": totals(week_rows),
                    "days": days,
                }
            )
            cursor += timedelta(days=7)
        return {
            **self._common(name, year, sport, all_rows, selected, start, end),
            "month": month,
            "totals_scope": "month",
            "limit": limit,
            "weeks": weeks,
        }

    def calendar(self, year: int, timezone: str | None = None, sport: str | None = None) -> dict:
        _validate_year(year)
        name, all_rows = self._read(timezone)
        selected = [row for row in all_rows if sport is None or row.sport == sport]
        start, end = date(year, 1, 1), date(year, 12, 31)
        by_day = defaultdict(list)
        for row in selected:
            if row.day is not None and start <= row.day <= end:
                by_day[row.day].append(row)
        months = []
        for month in range(1, 13):
            first, last = _month_window(year, month)
            month_rows = []
            days = []
            for offset in range(last.day):
                day = first + timedelta(days=offset)
                rows = by_day[day]
                month_rows.extend(rows)
                days.append({"date": day.isoformat(), "totals": totals(rows)})
            months.append(
                {
                    "month": month,
                    "start": first.isoformat(),
                    "end": last.isoformat(),
                    "totals": totals(month_rows),
                    "days": days,
                }
            )
        return {
            **self._common(name, year, sport, all_rows, selected, start, end),
            "totals_scope": "year",
            "months": months,
        }
