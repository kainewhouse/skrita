"""Home stat cards and progress ranges from stored results (home method 1.0.0).

Definitions are in docs/ALGORITHMS.md ("Home cards and progress"). Nothing here
reads canonical streams: inputs are activity rows, stored analysis metrics,
stored per-activity training results and stored best efforts.
"""

import json
import math
from calendar import monthrange
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

from skrita.training import TRAINING_VERSION, TrainingPlan, daily_series

if TYPE_CHECKING:
    from skrita.library import Library

HOME_VERSION = "1.0.0"
METRICS = ("distance_m", "elevation_gain_m", "moving_time_s")
RANGES = ("7D", "28D", "1M", "3M", "6M", "YTD", "1Y", "3Y", "ALL")
CHART_WEEKS = 12
BAND_WEEKS = 12
BAND_MINIMUM_WEEKS = 4
BAND_PERCENTILES = (0.25, 0.75)
FITNESS_DAYS = 90
FITNESS_CHANGE_DAYS = 30
ZONE_DAYS = 30
LOG_LIMIT = 40
EFFORT_LIMIT = 5
STREAK_RUNS = 10
LOAD_LABEL = "Skrita HRR zone load"


@dataclass(frozen=True, slots=True)
class Row:
    id: str
    name: str
    sport: str
    start: datetime | None
    day: date | None  # local date in the requested timezone
    training_day: date | None  # local date in the training reporting timezone
    distance_m: float | None
    elevation_gain_m: float | None
    moving_time_s: float | None
    elapsed_s: float | None
    analyzed: bool
    training: str  # scored, unscored or pending
    load: float | None
    zone_seconds: tuple[float, ...] | None  # current result with a heart-rate profile
    below_zone_seconds: float | None


def week_start(day: date) -> date:
    return day - timedelta(days=day.weekday())


def add_months(day: date, months: int) -> date:
    years, index = divmod(day.month - 1 + months, 12)
    year, month = day.year + years, index + 1
    return date(year, month, min(day.day, monthrange(year, month)[1]))


def totals(rows) -> dict:
    result = {"count": 0, **dict.fromkeys(METRICS, 0.0), "missing": dict.fromkeys(METRICS, 0)}
    for row in rows:
        result["count"] += 1
        for metric in METRICS:
            value = getattr(row, metric)
            if value is None:
                result["missing"][metric] += 1
            else:
                result[metric] += value
    return result


def change_pct(current: float, prior: float) -> float | None:
    return None if not prior else 100 * (current - prior) / prior


def percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    position = (len(ordered) - 1) * fraction
    low = math.floor(position)
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (position - low)


def range_window(name: str, as_of: date) -> tuple[date, date, date, date]:
    """Current start/end and prior start/end, all inclusive local dates."""
    if name == "7D":
        start = as_of - timedelta(days=6)
    elif name == "28D":
        start = as_of - timedelta(days=27)
    elif name in {"1M", "3M", "6M"}:
        start = add_months(as_of, -int(name[0])) + timedelta(days=1)
    elif name == "YTD":
        start = date(as_of.year, 1, 1)
    elif name == "1Y":
        start = add_months(as_of, -12) + timedelta(days=1)
    elif name == "3Y":
        start = add_months(as_of, -36) + timedelta(days=1)
    else:
        raise ValueError(f"Choose a range from {', '.join(RANGES)}")
    if name == "YTD":
        year = as_of.year - 1
        prior_start = date(year, 1, 1)
        prior_end = date(year, as_of.month, min(as_of.day, monthrange(year, as_of.month)[1]))
    else:
        prior_end = start - timedelta(days=1)
        prior_start = prior_end - (as_of - start)
    return start, as_of, prior_start, prior_end


def buckets(start: date, end: date, weekly: bool) -> list[tuple[date, date]]:
    result = []
    cursor = week_start(start) if weekly else start
    step = timedelta(days=7 if weekly else 1)
    while cursor <= end:
        last = cursor + step - timedelta(days=1)
        result.append((max(cursor, start), min(last, end)))
        cursor += step
    return result


def streak(rows: list[Row], as_of: date) -> dict:
    weeks = sorted({week_start(r.day) for r in rows if r.day is not None and r.day <= as_of})
    runs: list[list[date]] = []
    for week in weeks:
        if runs and (week - runs[-1][1]).days == 7:
            runs[-1][1] = week
        else:
            runs.append([week, week])
    current = week_start(as_of)
    includes = bool(runs) and runs[-1][1] == current
    live = runs[-1] if runs and runs[-1][1] >= current - timedelta(days=7) else None
    longest = max(reversed(runs), key=lambda r: (r[1] - r[0]).days, default=None)

    def length(run):
        return (run[1] - run[0]).days // 7 + 1 if run else 0

    def describe(run):
        return {
            "start": run[0].isoformat(),
            "end": (run[1] + timedelta(days=6)).isoformat(),
            "weeks": length(run),
        }

    return {
        "current_weeks": length(live),
        "current_start": live[0].isoformat() if live else None,
        "current_includes_this_week": includes,
        "longest_weeks": length(longest),
        "longest_start": longest[0].isoformat() if longest else None,
        "longest_end": (longest[1] + timedelta(days=6)).isoformat() if longest else None,
        "active_weeks": len(weeks),
        "runs": [describe(run) for run in reversed(runs[-STREAK_RUNS:])],
    }


def duration(row: Row) -> tuple[float | None, str | None]:
    if row.moving_time_s is not None:
        return row.moving_time_s, "moving"
    if row.elapsed_s is not None:
        return row.elapsed_s, "elapsed"
    return None, None


def log_week(rows: list[Row], start: date) -> dict:
    end = start + timedelta(days=6)
    inside = sorted((r for r in rows if r.day and start <= r.day <= end), key=order)
    listed = inside[:LOG_LIMIT]
    days = []
    for offset in range(7):
        day = start + timedelta(days=offset)
        entries = []
        for row in listed:
            if row.day == day:
                seconds, basis = duration(row)
                entries.append(
                    {
                        "id": row.id,
                        "name": row.name,
                        "sport": row.sport,
                        "duration_s": seconds,
                        "duration_basis": basis,
                        "distance_m": row.distance_m,
                    }
                )
        days.append({"date": day.isoformat(), "activities": entries})
    return {
        "start": start.isoformat(),
        "end": end.isoformat(),
        "days": days,
        "truncated": len(inside) - len(listed),
    }


def order(row: Row):
    return (row.start or datetime.min.replace(tzinfo=ZoneInfo("UTC")), row.id)


def load_week(rows: list[Row], start: date) -> dict:
    end = start + timedelta(days=6)
    inside = [r for r in rows if r.day and start <= r.day <= end]
    return {
        "start": start.isoformat(),
        "end": end.isoformat(),
        "total": sum(r.load for r in inside if r.training == "scored"),
        "scored": sum(r.training == "scored" for r in inside),
        "unscored": sum(r.training == "unscored" for r in inside),
        "pending": sum(r.training == "pending" for r in inside),
    }


def cumulative_load(rows: list[Row], start: date, as_of: date) -> list[float | None]:
    result, running = [], 0.0
    for offset in range(7):
        day = start + timedelta(days=offset)
        if day > as_of:
            result.append(None)
            continue
        running += sum(r.load for r in rows if r.day == day and r.training == "scored")
        result.append(running)
    return result


def weekly_load(rows: list[Row], as_of: date) -> dict:
    current = week_start(as_of)
    dated = [r for r in rows if r.day is not None and r.day <= as_of]
    first = min((r.day for r in dated), default=None)
    sample = []
    for k in range(1, BAND_WEEKS + 1):
        start = current - timedelta(days=7 * k)
        if first is None or start < week_start(first):
            continue
        week = load_week(dated, start)
        if not week["pending"]:
            sample.append(week)
    band, reason = None, None
    if len(sample) < BAND_MINIMUM_WEEKS:
        reason = "insufficient_history"
    elif not any(w["scored"] for w in sample):
        reason = "no_scored_activities"
    else:
        values = [w["total"] for w in sample]
        band = {
            "low": percentile(values, BAND_PERCENTILES[0]),
            "high": percentile(values, BAND_PERCENTILES[1]),
            "weeks_used": len(sample),
            "window_weeks": BAND_WEEKS,
            "method": "p25_p75_linear",
        }
    this_week = load_week(dated, current)
    status = "unknown"
    if band:
        total = this_week["total"]
        status = "below" if total < band["low"] else "above" if total > band["high"] else "within"
    previous = current - timedelta(days=7)
    inside = sorted((r for r in dated if current <= r.day), key=order)
    return {
        "method": "hr_zone_load",
        "label": LOAD_LABEL,
        "this_week": this_week,
        "last_week": load_week(dated, previous),
        "band": band,
        "band_reason": reason,
        "status": status,
        "this_week_cumulative": cumulative_load(dated, current, as_of),
        "last_week_cumulative": cumulative_load(dated, previous, as_of),
        "weeks": [
            load_week(dated, current - timedelta(days=7 * k)) for k in reversed(range(CHART_WEEKS))
        ],
        "activities": [
            {
                "id": r.id,
                "name": r.name,
                "sport": r.sport,
                "date": r.day.isoformat(),
                "load": r.load if r.training == "scored" else None,
                "state": r.training,
            }
            for r in inside[:LOG_LIMIT]
        ],
        "activities_truncated": max(0, len(inside) - LOG_LIMIT),
    }


def zone_summary(rows: list[Row], as_of: date) -> dict:
    def window(start: date, end: date):
        seconds, below, used, excluded = [0.0] * 5, 0.0, 0, 0
        for r in rows:
            if r.day is None or not start <= r.day <= end:
                continue
            if r.zone_seconds is None:
                excluded += 1
                continue
            used += 1
            seconds = [a + b for a, b in zip(seconds, r.zone_seconds, strict=True)]
            below += r.below_zone_seconds or 0.0
        return seconds, below, used, excluded

    start = as_of - timedelta(days=ZONE_DAYS - 1)
    prior_end = start - timedelta(days=1)
    seconds, below, used, excluded = window(start, as_of)
    prior, prior_below, _, _ = window(prior_end - timedelta(days=ZONE_DAYS - 1), prior_end)
    top = max(range(5), key=lambda i: (seconds[i], i)) if any(seconds) else None
    return {
        "days": ZONE_DAYS,
        "start": start.isoformat(),
        "end": as_of.isoformat(),
        "zone_seconds": seconds,
        "below_zone_seconds": below,
        "prior_zone_seconds": prior,
        "prior_below_zone_seconds": prior_below,
        "activity_count": used,
        "excluded_count": excluded,
        "top_zone": top + 1 if top is not None else None,
        "top_zone_change_s": seconds[top] - prior[top] if top is not None else None,
    }


def monthly(rows: list[Row], as_of: date) -> dict:
    this_start = as_of.replace(day=1)
    last_end = this_start - timedelta(days=1)
    last_start = last_end.replace(day=1)

    by_day: dict[date, list[Row]] = {}
    for r in rows:
        if r.day and last_start <= r.day <= as_of:
            by_day.setdefault(r.day, []).append(r)

    def series(start: date, end: date):
        days, running = [], {"count": 0, **dict.fromkeys(METRICS, 0.0)}
        for offset in range((end - start).days + 1):
            day = start + timedelta(days=offset)
            for r in by_day.get(day, ()):
                running["count"] += 1
                for metric in METRICS:
                    running[metric] += getattr(r, metric) or 0.0
            days.append({"date": day.isoformat(), **running})
        return {"start": start.isoformat(), "end": end.isoformat(), "days": days}

    same_day = last_start + timedelta(days=min(as_of.day, last_end.day) - 1)
    return {
        "this_month": series(this_start, as_of),
        "last_month": series(last_start, last_end),
        "this_month_totals": totals(r for r in rows if r.day and this_start <= r.day <= as_of),
        "last_month_same_day_totals": totals(
            r for r in rows if r.day and last_start <= r.day <= same_day
        ),
        "last_month_totals": totals(r for r in rows if r.day and last_start <= r.day <= last_end),
        "same_day": same_day.isoformat(),
    }


def fitness(rows: list[Row], as_of: date, plan: TrainingPlan) -> dict:
    entries = [(r.training_day, r.load if r.training == "scored" else None) for r in rows]
    start = as_of - timedelta(days=FITNESS_DAYS - 1)
    series = daily_series(entries, start, as_of, plan)
    days = series["days"]
    last = days[-1]
    earlier = days[-1 - FITNESS_CHANGE_DAYS]
    change = (
        last["fitness"] - earlier["fitness"]
        if last["fitness"] is not None and earlier["fitness"] is not None
        else None
    )
    return {
        "method": series["method"],
        "version": series["version"],
        "timezone": series["timezone"],
        "fitness_days": plan.fitness_days,
        "fatigue_days": plan.fatigue_days,
        "current": last["fitness"],
        "fatigue": last["fatigue"],
        "form": last["form"],
        "change_30_days": change,
        "flags": last["flags"],
        "pending_activity_count": sum(r.training == "pending" for r in rows),
        "days": [{k: d[k] for k in ("date", "fitness", "fatigue", "form", "load")} for d in days],
    }


class HomeService:
    """One read snapshot per request; computation is pure over the fetched rows."""

    def __init__(self, library: "Library"):
        self.library = library

    def _read(self, timezone: str | None, as_of: date | None, efforts: bool = True):
        from skrita.training_store import TrainingStore

        if timezone:
            ZoneInfo(timezone)  # reject an unknown zone before reading
        with self.library.db.connect() as c:
            c.execute("BEGIN")
            revision, plan = TrainingStore._settings(c)
            # Multi-path json_extract parses each stored document once and
            # returns a small JSON array; split arrays are never materialized.
            raw = c.execute(
                """SELECT a.id,a.name,a.sport,a.start,
                json_extract(a.analysis_json,'$.metrics.distance_m.value',
                    '$.metrics.elevation_gain_m.value','$.metrics.moving_time_s.value',
                    '$.metrics.elapsed_s.value') AS metrics,
                (t.activity_id IS NOT NULL AND t.settings_revision=? AND t.method_version=?
                    AND t.stream_hash=a.stream_hash AND t.metadata_revision=a.metadata_revision)
                    AS training_current,
                json_extract(t.result_json,'$.load','$.zone_seconds','$.below_zone_seconds',
                    '$.profile_from') AS training
                FROM activities a LEFT JOIN activity_training t ON t.activity_id=a.id
                WHERE a.deleted_at IS NULL""",
                (revision, TRAINING_VERSION),
            ).fetchall()
            ranked = []
            if efforts:
                ranked = c.execute(
                    """SELECT * FROM (SELECT e.id,e.activity_id,e.kind,e.target,e.value,e.start,
                    a.sport,a.name AS activity_name,
                    ROW_NUMBER() OVER (PARTITION BY a.sport,e.kind,e.target ORDER BY
                        CASE WHEN e.kind='power' THEN -e.value ELSE e.value END,e.start,e.id) AS rank
                    FROM best_efforts e JOIN activities a ON a.id=e.activity_id
                    WHERE a.deleted_at IS NULL AND e.eligible=1 AND e.excluded=0) WHERE rank=1"""
                ).fetchall()
        name = timezone or plan.timezone
        zone = ZoneInfo(name)
        day = as_of or datetime.now(zone).date()
        if not 1970 <= day.year <= 2200:
            raise ValueError("Choose an as_of date between 1970 and 2200")
        training_zone = ZoneInfo(plan.timezone)
        rows = []
        for r in raw:
            start = datetime.fromisoformat(r["start"]) if r["start"] else None
            distance, gain, moving, elapsed = (
                json.loads(r["metrics"]) if r["metrics"] else (None, None, None, None)
            )
            load, zones, below, profile = (
                json.loads(r["training"]) if r["training"] else (None, None, None, None)
            )
            current = bool(r["training_current"])
            if not current:
                state = "pending"
            else:
                state = "scored" if load is not None else "unscored"
            profiled = current and profile is not None and zones
            rows.append(
                Row(
                    id=r["id"],
                    name=r["name"],
                    sport=r["sport"],
                    start=start,
                    day=start.astimezone(zone).date() if start else None,
                    training_day=start.astimezone(training_zone).date() if start else None,
                    distance_m=distance,
                    elevation_gain_m=gain,
                    moving_time_s=moving,
                    elapsed_s=elapsed,
                    analyzed=r["metrics"] is not None,
                    training=state,
                    load=load if state == "scored" else None,
                    zone_seconds=tuple(zones) if profiled else None,
                    below_zone_seconds=below if profiled else None,
                )
            )
        return name, zone, day, plan, rows, [dict(e) for e in ranked]

    def home(
        self, timezone: str | None = None, sport: str | None = None, as_of: date | None = None
    ) -> dict:
        name, zone, day, plan, all_rows, efforts = self._read(timezone, as_of)
        sports: dict[str, int] = {}
        for r in all_rows:
            sports[r.sport] = sports.get(r.sport, 0) + 1
        rows = [r for r in all_rows if sport is None or r.sport == sport]
        dated = [r for r in rows if r.day is not None and r.day <= day]
        current = week_start(day)
        weeks = []
        for k in reversed(range(CHART_WEEKS)):
            start = current - timedelta(days=7 * k)
            end = start + timedelta(days=6)
            weeks.append(
                {
                    "start": start.isoformat(),
                    "end": end.isoformat(),
                    **totals(r for r in dated if start <= r.day <= end),
                }
            )
        best = [e for e in efforts if sport is None or e["sport"] == sport]
        best.sort(key=lambda e: (datetime.fromisoformat(e["start"]), e["id"]), reverse=True)
        return {
            "version": HOME_VERSION,
            "timezone": name,
            "as_of": day.isoformat(),
            "sport": sport,
            "week_start": "monday",
            "sports": [{"sport": k, "count": v} for k, v in sorted(sports.items())],
            "activity_count": len(rows),
            "undated_count": sum(r.day is None for r in rows),
            "pending_analysis_count": sum(not r.analyzed for r in rows),
            "this_week": {
                "start": weeks[-1]["start"],
                "end": weeks[-1]["end"],
                "totals": {k: v for k, v in weeks[-1].items() if k not in {"start", "end"}},
                "weeks": weeks,
            },
            "streak": streak(rows, day),
            "training_log": {
                "this_week": log_week(dated, current),
                "last_week": log_week(dated, current - timedelta(days=7)),
            },
            "fitness": fitness(rows, day, plan),
            "weekly_load": weekly_load(rows, day),
            "zones": zone_summary(dated, day),
            "best_efforts": {
                "ranking": "current_library",
                "items": [
                    {
                        "id": e["id"],
                        "activity_id": e["activity_id"],
                        "activity_name": e["activity_name"],
                        "sport": e["sport"],
                        "kind": e["kind"],
                        "target": e["target"],
                        "value": e["value"],
                        "start": e["start"],
                        "date": datetime.fromisoformat(e["start"])
                        .astimezone(zone)
                        .date()
                        .isoformat(),
                    }
                    for e in best[:EFFORT_LIMIT]
                ],
            },
            "monthly": monthly(dated, day),
        }

    def progress(
        self,
        range_: str,
        timezone: str | None = None,
        sport: str | None = None,
        as_of: date | None = None,
    ) -> dict:
        if range_ not in RANGES:
            raise ValueError(f"Choose a range from {', '.join(RANGES)}")
        name, _, day, _, all_rows, _ = self._read(timezone, as_of, efforts=False)
        if range_ == "ALL":
            start = min(
                (
                    r.day
                    for r in all_rows
                    if r.day is not None and r.day <= day and (sport is None or r.sport == sport)
                ),
                default=day,
            )
            end, prior_start, prior_end = day, start, start
        else:
            start, end, prior_start, prior_end = range_window(range_, day)
        rows = [
            r
            for r in all_rows
            if (sport is None or r.sport == sport)
            and r.day is not None
            and prior_start <= r.day <= end
        ]
        current = totals(r for r in rows if start <= r.day <= end)
        prior = totals(r for r in rows if range_ != "ALL" and prior_start <= r.day <= prior_end)
        weekly = range_ not in {"7D", "28D", "1M"}
        long_range = range_ in {"3Y", "ALL"}
        if long_range:
            intervals = []
            cursor = start
            step = 12 if (end - start).days > 365 * 8 else 1
            while cursor <= end:
                next_month = add_months(cursor.replace(day=1), step)
                intervals.append((cursor, min(end, next_month - timedelta(days=1))))
                cursor = next_month
        else:
            intervals = buckets(start, end, weekly)
        return {
            "version": HOME_VERSION,
            "range": range_,
            "timezone": name,
            "as_of": day.isoformat(),
            "sport": sport,
            "start": start.isoformat(),
            "end": end.isoformat(),
            "prior_start": prior_start.isoformat(),
            "prior_end": prior_end.isoformat(),
            "bucket": ("year" if step == 12 else "month")
            if long_range
            else ("week" if weekly else "day"),
            "totals": current,
            "prior_totals": prior,
            "change_pct": {
                metric: change_pct(current[metric], prior[metric]) for metric in ("count", *METRICS)
            },
            "buckets": [
                {
                    "start": a.isoformat(),
                    "end": b.isoformat(),
                    **totals(r for r in rows if a <= r.day <= b),
                }
                for a, b in intervals
            ],
        }
