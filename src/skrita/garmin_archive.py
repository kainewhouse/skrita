"""Keep everything the Garmin Personal API reports, unmodified, for later use.

Nothing is interpreted here. Each documented data endpoint is one dataset; each
response is stored as received under a day, 28-day window or activity key.
Recent periods are refreshed until Garmin stops revising them, and history is
filled newest first in small batches.
"""

import gzip
import json
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import TYPE_CHECKING

from skrita.jobs import now_iso

if TYPE_CHECKING:
    from skrita.library import Library
    from skrita.providers.garmin import GarminProvider

WINDOW_DAYS = 28  # longest range every range endpoint accepts (steps and stress reject 31)
WINDOW_ANCHOR = date(2010, 1, 4)
SETTLE_DAYS = 7  # late watch syncs revise recent days
REFRESH = timedelta(hours=12)
RETRY_ERRORS = timedelta(days=30)
RETRY_SERVER_ERRORS = timedelta(hours=2)
REJECTIONS_BEFORE_SKIP = 3


@dataclass(frozen=True)
class Dataset:
    name: str
    kind: str  # "static", "window", "day" or "activity"
    path: str
    params: dict[str, str] = field(default_factory=dict)


# Every data endpoint in Garmin's Personal API reference (OpenAPI 1.0.0, read
# 2026-12-15), except the activity list and original files, which sync.py
# already stores, and weight/all, which overlaps weight/range.
DATASETS = (
    Dataset("daily-summaries", "window", "/usersummary-service/v2/dailysummaries",
            {"startDate": "{start}", "endDate": "{end}"}),
    Dataset("heart-rate-zones", "static", "/biometric-service/heartRateZones/v2"),
    Dataset("profile-settings", "static", "/userprofile-service/userprofile/settings"),
    Dataset("activity-types", "static", "/activity-service/activity/activityTypes/simple"),
    Dataset("steps", "window", "/usersummary-service/stats/steps/daily/{start}/{end}"),
    Dataset("stress", "window", "/usersummary-service/stats/stress/daily/{start}/{end}"),
    Dataset("hydration", "window", "/usersummary-service/stats/hydration/daily/{start}/{end}"),
    Dataset("weight", "window", "/weight-service/weight/range/{start}/{end}",
            {"includeAll": "true"}),
    Dataset("weight-goals", "window",
            "/goal-service/goal/user/effective/weightgoal/{start}/{end}"),
    Dataset("sleep-summaries", "window", "/sleep-service/sleep/dailySleepSummariesByDate",
            {"startDate": "{start}", "endDate": "{end}"}),
    Dataset("body-battery", "window", "/wellness-service/wellness/bodyBattery/reports/daily",
            {"startDate": "{start}", "endDate": "{end}"}),
    Dataset("hrv-summaries", "window", "/hrv-service/hrv/daily/{start}/{end}"),
    Dataset("vo2-max", "window", "/metrics-service/metrics/maxmet/daily/{start}/{end}"),
    Dataset("wellness-activities", "window",
            "/wellnessactivity-service/activity/summary/range/{start}/{end}"),
    Dataset("sleep", "day", "/sleep-service/sleep/dailySleep", {"date": "{start}"}),
    Dataset("heart-rate", "day", "/wellness-service/wellness/dailyHeartRate",
            {"date": "{start}"}),
    Dataset("hrv", "day", "/hrv-service/hrv/{start}"),
    Dataset("spo2", "day", "/wellness-service/wellness/daily/spo2acclimation/{start}"),
    Dataset("fitness-age", "day", "/fitnessage-service/fitnessage/v2/{start}"),
    Dataset("user-summary", "day", "/usersummary-service/usersummary/daily",
            {"calendarDate": "{start}"}),
    Dataset("food-logs", "day", "/nutrition-service/food/logs/{start}"),
    Dataset("menstrual-cycle", "day", "/periodichealth-service/menstrualcycle/summary/{start}"),
    Dataset("menstrual-cycle-day", "day",
            "/periodichealth-service/menstrualcycle/dayview/{start}", {"todayDate": "{today}"}),
    Dataset("activity", "activity", "/activity-service/activity/{start}"),
    Dataset("activity-workouts", "activity", "/activity-service/activity/{start}/workouts"),
)  # fmt: skip
BY_NAME = {d.name: d for d in DATASETS}


def window_start(day: date) -> date:
    return WINDOW_ANCHOR + (day - WINDOW_ANCHOR) // timedelta(days=WINDOW_DAYS) * timedelta(
        days=WINDOW_DAYS
    )


def unpack(payload: bytes | None):
    return None if payload is None else json.loads(gzip.decompress(payload))


class GarminArchive:
    def __init__(self, library: "Library", now: Callable[[], datetime] | None = None):
        self.library = library
        self.now = now or (lambda: datetime.now(UTC))

    def _plan(self) -> Iterator[tuple[Dataset, str]]:
        """Requests still needed: account settings, recent periods, then history."""
        today = self.now().astimezone().date()
        with self.library.db.connect() as c:
            c.execute("BEGIN")
            held = {
                (r["dataset"], r["key"]): r
                for r in c.execute(
                    "SELECT dataset,key,status,fetched_at,settled,payload IS NOT NULL AS has_payload"
                    " FROM garmin_data"
                )
            }
            first = c.execute(
                "SELECT min(start) FROM activities WHERE deleted_at IS NULL"
            ).fetchone()[0]
            activities = [
                r["external_id"]
                for r in c.execute(
                    """SELECT s.external_id FROM sources s LEFT JOIN activities a
                    ON a.import_hash=s.import_hash WHERE s.provider='garmin'
                    GROUP BY s.external_id ORDER BY max(a.start) DESC,s.external_id DESC"""
                )
            ]
            # Days Garmin has any summary for; before the watch there is nothing to ask.
            worn: set[str] = set()
            for row in c.execute(
                "SELECT payload FROM garmin_data WHERE dataset='daily-summaries'"
                " AND payload IS NOT NULL"
            ):
                body = unpack(row["payload"])
                rows = body.get("data") if isinstance(body, dict) else None
                worn.update(r["calendarDate"] for r in rows or [] if r.get("calendarDate"))

        def needed(dataset: Dataset, key: str) -> bool:
            row = held.get((dataset.name, key))
            if row is None:
                return True
            age = self.now() - datetime.fromisoformat(row["fetched_at"])
            if 500 <= row["status"] < 600:
                return age >= RETRY_SERVER_ERRORS
            if not 200 <= row["status"] < 300:
                return age >= RETRY_ERRORS
            return not row["settled"] and age >= REFRESH

        def unused(dataset: Dataset) -> bool:
            """No content for any recent day: the owner does not use this feature."""
            rows = [held.get((dataset.name, day.isoformat())) for day in recent]
            return all(
                row is not None and row["status"] == 204 and not row["has_payload"] for row in rows
            )

        def kind(name: str) -> list[Dataset]:
            return [d for d in DATASETS if d.kind == name]

        oldest = min(date.fromisoformat(first[:10]), today) if first else today
        recent = [today - timedelta(days=n) for n in range(SETTLE_DAYS + 1)]
        windows, start = [], window_start(today)
        while start >= window_start(oldest):
            windows.append(start)
            start -= timedelta(days=WINDOW_DAYS)
        history = [d for d in kind("day") if not unused(d)]
        groups = (
            [(d, "-") for d in kind("static")],
            [(d, w.isoformat()) for w in windows[:2] for d in kind("window")],
            [(d, day.isoformat()) for day in recent for d in kind("day")],
            [(d, w.isoformat()) for d in kind("window") for w in windows[2:]],
            [(d, id_) for id_ in activities for d in kind("activity")],
            [
                (d, day)
                for day in sorted(worn, reverse=True)
                if day < recent[-1].isoformat()
                for d in history
            ],
        )
        for group in groups:
            yield from ((d, key) for d, key in group if needed(d, key))

    def run(
        self,
        provider: "GarminProvider",
        limit: int = 30,
        pause_s: float = 2.0,
        interrupted: Callable[[], bool] = lambda: False,
    ) -> dict:
        """Fetch up to ``limit`` responses. Rate limits and bad keys stop the batch."""
        requests = stored = rejected = 0
        refusals: dict[str, int] = {}
        complete = True
        for dataset, key in self._plan():
            if refusals.get(dataset.name, 0) >= REJECTIONS_BEFORE_SKIP:
                complete = False
                continue
            if requests >= limit or interrupted():
                complete = False
                break
            if requests and pause_s:
                time.sleep(pause_s)
            requests += 1
            status, body = self._fetch(provider, dataset, key)
            self._store(dataset, key, status, body)
            if 200 <= status < 300:
                stored += 1
                refusals.pop(dataset.name, None)
            else:
                rejected += 1
                refusals[dataset.name] = refusals.get(dataset.name, 0) + 1
        return {
            "requests": requests,
            "stored": stored,
            "rejected": rejected,
            "up_to_date": complete,
        }

    def _fetch(self, provider: "GarminProvider", dataset: Dataset, key: str):
        today = self.now().astimezone().date()
        end = key
        if dataset.kind == "window":
            end = min(date.fromisoformat(key) + timedelta(days=WINDOW_DAYS - 1), today).isoformat()
        values = {"start": key, "end": end, "today": today.isoformat()}
        return provider.raw(
            dataset.path.format(**values),
            **{name: value.format(**values) for name, value in dataset.params.items()},
        )

    def _store(self, dataset: Dataset, key: str, status: int, body: bytes | None):
        today = self.now().astimezone().date()
        settled = dataset.kind == "activity"
        if dataset.kind in {"day", "window"}:
            last = date.fromisoformat(key) + timedelta(
                days=WINDOW_DAYS - 1 if dataset.kind == "window" else 0
            )
            settled = (today - last).days > SETTLE_DAYS
        ok = 200 <= status < 300
        payload = gzip.compress(body, mtime=0) if ok and body else None
        with self.library.db.transaction() as c:
            # A later refusal must not erase data already received.
            c.execute(
                """INSERT INTO garmin_data VALUES (?,?,?,?,?,?) ON CONFLICT(dataset,key)
                DO UPDATE SET status=excluded.status,fetched_at=excluded.fetched_at,
                settled=excluded.settled,
                payload=CASE WHEN ? THEN excluded.payload ELSE payload END""",
                (dataset.name, key, status, payload, now_iso(), int(settled), payload is not None),
            )

    def status(self) -> dict:
        with self.library.db.connect() as c:
            rows = c.execute(
                """SELECT dataset,sum(payload IS NOT NULL) AS stored,
                sum(status NOT BETWEEN 200 AND 299) AS rejected,
                min(CASE WHEN payload IS NOT NULL THEN key END) AS first,
                max(CASE WHEN payload IS NOT NULL THEN key END) AS last,
                sum(coalesce(length(payload),0)) AS bytes FROM garmin_data GROUP BY dataset"""
            ).fetchall()
        return {
            "datasets": {
                r["dataset"]: {k: r[k] for k in ("stored", "rejected", "first", "last", "bytes")}
                for r in rows
            },
            "remaining_requests": sum(1 for _ in self._plan()),
        }

    def get(self, dataset: str, key: str = "-"):
        if dataset not in BY_NAME:
            raise ValueError(f"Unknown dataset; choose from {', '.join(BY_NAME)}")
        with self.library.db.connect() as c:
            row = c.execute(
                "SELECT * FROM garmin_data WHERE dataset=? AND key=?", (dataset, key)
            ).fetchone()
        if row is None:
            raise KeyError("Nothing stored for that dataset and key")
        return {
            "dataset": dataset,
            "key": key,
            "status": row["status"],
            "fetched_at": row["fetched_at"],
            "data": unpack(row["payload"]),
        }
