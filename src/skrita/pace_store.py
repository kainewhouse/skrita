"""Persistence, jobs and library-wide queries for pace analysis."""

import json
from datetime import date, datetime, timedelta
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

from skrita.jobs import enqueue, now_iso
from skrita.metadata import ConflictError
from skrita.pace import (
    PACE_SPORTS,
    PACE_VERSION,
    RIEGEL_EXPONENT,
    WINDOW_DAYS,
    PaceMeasurement,
    PacePlan,
    PaceSettingsInput,
    ThresholdPace,
    estimate_threshold,
    measure_pace,
    pace_zones,
    predict,
)
from skrita.training_store import TrainingStore

if TYPE_CHECKING:
    from skrita.library import Library

_SPORTS = ",".join(f"'{sport}'" for sport in PACE_SPORTS)
_CURRENT = "p.stream_hash=a.stream_hash AND p.sport=a.sport AND p.method_version=?"


class PaceStore:
    def __init__(self, library: "Library"):
        self.library = library

    # Settings: append-only revisions, applied when results are read.

    @staticmethod
    def _settings(c) -> tuple[int, PacePlan]:
        row = c.execute("""SELECT s.* FROM pace_settings s JOIN pace_state t
            ON t.revision=s.revision WHERE t.singleton=1""").fetchone()
        return row["revision"], PacePlan.model_validate_json(row["plan_json"])

    def settings(self) -> dict:
        with self.library.db.connect() as c:
            revision, plan = self._settings(c)
        return {
            "revision": revision,
            "plan": plan.model_dump(mode="json"),
            "method_version": PACE_VERSION,
        }

    def update_settings(self, body: PaceSettingsInput) -> dict:
        with self.library.db.transaction() as c:
            revision, previous = self._settings(c)
            if revision != body.expected_revision:
                raise ConflictError("Pace settings changed; reload before editing")
            return self._save(c, revision, previous, body.plan)

    def set_threshold(self, threshold: ThresholdPace) -> dict:
        """Add one dated threshold pace, replacing the value on that date."""
        with self.library.db.transaction() as c:
            revision, previous = self._settings(c)
            kept = [t for t in previous.thresholds if t.effective_from != threshold.effective_from]
            plan = PacePlan(**(previous.model_dump() | {"thresholds": [*kept, threshold]}))
            return self._save(c, revision, previous, plan)

    @staticmethod
    def _save(c, revision: int, previous: PacePlan, plan: PacePlan) -> dict:
        if previous == plan:
            return {"revision": revision, "changed": False}
        revision += 1
        c.execute(
            "INSERT INTO pace_settings VALUES (?,?,?)",
            (revision, plan.model_dump_json(), now_iso()),
        )
        c.execute("UPDATE pace_state SET revision=? WHERE singleton=1", (revision,))
        return {"revision": revision, "changed": True}

    # Jobs

    @staticmethod
    def _key(id_: str, row) -> str:
        return f"pace:{id_}:{row['stream_hash']}:{row['sport']}:{PACE_VERSION}"

    def enqueue(self, c, id_: str, force: bool = False) -> str | None:
        """Queue a measurement of a run unless a current one exists."""
        row = c.execute(
            f"""SELECT a.stream_hash,a.sport,EXISTS (SELECT 1 FROM activity_pace p
                WHERE p.activity_id=a.id AND {_CURRENT}) AS current
            FROM activities a WHERE a.id=? AND a.deleted_at IS NULL AND a.sport IN ({_SPORTS})""",
            (PACE_VERSION, id_),
        ).fetchone()
        if row is None or row["current"] and not force:
            return None
        return enqueue(c, "pace", self._key(id_, row), {"activity_id": id_}, rerun=True)

    def enqueue_missing(self):
        # Unlike enqueue(), a permanently failed job is not retried on every start.
        with self.library.db.transaction() as c:
            rows = c.execute(
                f"""SELECT a.id,a.stream_hash,a.sport FROM activities a
                WHERE a.deleted_at IS NULL AND a.sport IN ({_SPORTS}) AND NOT EXISTS
                (SELECT 1 FROM activity_pace p WHERE p.activity_id=a.id AND {_CURRENT})""",
                (PACE_VERSION,),
            ).fetchall()
            for row in rows:
                enqueue(c, "pace", self._key(row["id"], row), {"activity_id": row["id"]})

    def calculate_activity(self, id_: str):
        row, activity = self.library.activity(id_, include_deleted=True)
        if row["deleted_at"] or row["sport"] not in PACE_SPORTS:
            return
        result = measure_pace(activity.model_copy(update={"sport": row["sport"]}))
        with self.library.db.transaction() as c:
            fresh = c.execute(
                "SELECT stream_hash,sport,deleted_at FROM activities WHERE id=?", (id_,)
            ).fetchone()
            if fresh["deleted_at"] or any(fresh[k] != row[k] for k in ("stream_hash", "sport")):
                return
            c.execute(
                "INSERT OR REPLACE INTO activity_pace VALUES (?,?,?,?,?,?)",
                (
                    id_,
                    row["stream_hash"],
                    row["sport"],
                    PACE_VERSION,
                    result.model_dump_json(),
                    now_iso(),
                ),
            )

    # Queries: stored results from one read snapshot

    @staticmethod
    def _efforts(c, last_day: date, days: int, zone: ZoneInfo) -> tuple[list[dict], int, int]:
        """Usable outdoor efforts in the window, with used and left-out run counts."""
        first_day = last_day - timedelta(days=days - 1)
        rows = c.execute(
            f"""SELECT a.id,a.name,a.start,json_extract(p.result_json,'$.efforts') AS efforts,
            json_extract(p.result_json,'$.warnings') AS warnings,
            EXISTS (SELECT 1 FROM record_reviews r WHERE r.activity_id=a.id
                AND r.kind='distance' AND r.excluded=1) AS excluded
            FROM activities a JOIN activity_pace p ON p.activity_id=a.id
            WHERE a.deleted_at IS NULL AND a.sport='running' AND {_CURRENT}
            AND a.start>=? AND a.start<? ORDER BY a.start,a.id""",
            (
                PACE_VERSION,
                (first_day - timedelta(days=1)).isoformat(),
                (last_day + timedelta(days=2)).isoformat(),
            ),
        ).fetchall()
        efforts, used, left_out = [], 0, 0
        for row in rows:
            day = _local_day(row["start"], zone)
            if not first_day <= day <= last_day:
                continue
            if row["excluded"] or "implausible_pace" in json.loads(row["warnings"]):
                left_out += 1
                continue
            used += 1
            efforts += [
                {
                    "distance_m": e["distance_m"],
                    "seconds": e["seconds"],
                    "activity_id": row["id"],
                    "activity_name": row["name"],
                    "date": day.isoformat(),
                }
                for e in json.loads(row["efforts"])
            ]
        return efforts, used, left_out

    def _threshold(self, c, plan: PacePlan, day: date | None, zone: ZoneInfo) -> dict | None:
        entered = plan.threshold_for(day)
        if entered:
            return {
                "threshold_s_per_km": entered.threshold_s_per_km,
                "method": "entered",
                "effective_from": entered.effective_from.isoformat(),
                "source": None,
            }
        if day is None or not plan.use_estimate:
            return None
        found = estimate_threshold(self._efforts(c, day, WINDOW_DAYS, zone)[0])
        return found and found | {"method": "estimated", "effective_from": None}

    def activity_result(self, id_: str) -> dict:
        with self.library.db.connect() as c:
            c.execute("BEGIN")
            revision, plan = self._settings(c)
            _, training = TrainingStore._settings(c)
            zone = ZoneInfo(training.timezone)
            row = c.execute(
                f"""SELECT a.sport,a.start,a.stream_hash,p.result_json FROM activities a
                LEFT JOIN activity_pace p ON p.activity_id=a.id AND {_CURRENT}
                WHERE a.id=? AND a.deleted_at IS NULL""",
                (PACE_VERSION, id_),
            ).fetchone()
            if row is None:
                raise KeyError("Activity not found")
            common = {
                "activity_id": id_,
                "method_version": PACE_VERSION,
                "settings_revision": revision,
                "result": None,
            }
            if row["sport"] not in PACE_SPORTS:
                return common | {"state": "not_applicable"}
            if row["result_json"] is None:
                job = c.execute(
                    "SELECT status FROM jobs WHERE dedupe_key=?", (self._key(id_, row),)
                ).fetchone()
                failed = job is not None and job["status"] == "failed"
                return common | {"state": "failed" if failed else "pending"}
            measured = PaceMeasurement.model_validate_json(row["result_json"])
            threshold = self._threshold(c, plan, _local_day(row["start"], zone), zone)
        result = measured.model_dump(mode="json", exclude={"speed_seconds", "version"})
        result |= {"threshold": threshold, "zones": []}
        if threshold is None:
            result["warnings"].append("missing_threshold_pace")
        elif measured.speed_seconds:
            result["zones"] = pace_zones(measured, threshold["threshold_s_per_km"], plan)
        return common | {"state": "ready", "result": result}

    def predictions(
        self, as_of: date | None = None, days: int = WINDOW_DAYS, timezone: str | None = None
    ) -> dict:
        """Race times supported by the last `days` days of outdoor runs."""
        if not 7 <= days <= 730:
            raise ValueError("Choose between 7 and 730 days")
        with self.library.db.connect() as c:
            c.execute("BEGIN")
            _, plan = self._settings(c)
            _, training = TrainingStore._settings(c)
            name = timezone or training.timezone
            zone = ZoneInfo(name)
            day = as_of or datetime.now(zone).date()
            efforts, used, left_out = self._efforts(c, day, days, zone)
            threshold = self._threshold(c, plan, day, zone)
            pending = c.execute(
                f"""SELECT count(*) FROM activities a WHERE a.deleted_at IS NULL
                AND a.sport IN ({_SPORTS}) AND NOT EXISTS
                (SELECT 1 FROM activity_pace p WHERE p.activity_id=a.id AND {_CURRENT})""",
                (PACE_VERSION,),
            ).fetchone()[0]
        bounds = (
            pace_zones(PaceMeasurement(), threshold["threshold_s_per_km"], plan)
            if threshold
            else []
        )
        return {
            "method_version": PACE_VERSION,
            "method": f"riegel_{RIEGEL_EXPONENT}",
            "as_of": day.isoformat(),
            "days": days,
            "timezone": name,
            "activity_count": used,
            "excluded_activity_count": left_out,
            "pending_activity_count": pending,
            "predictions": predict(efforts),
            "threshold": threshold,
            "zones": [{k: v for k, v in z.items() if k != "seconds"} for z in bounds],
        }


def _local_day(start: str | None, zone: ZoneInfo) -> date | None:
    return datetime.fromisoformat(start).astimezone(zone).date() if start else None
