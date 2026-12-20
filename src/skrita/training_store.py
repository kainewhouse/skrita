"""Persistence and job coordination for independently versioned training inputs."""

import json
from datetime import date, datetime
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

from skrita.jobs import enqueue, now_iso
from skrita.metadata import ConflictError, effective_activity
from skrita.training import (
    TRAINING_VERSION,
    TrainingPlan,
    TrainingSettingsInput,
    calculate_load,
    daily_series,
)

if TYPE_CHECKING:
    from skrita.library import Library


class TrainingStore:
    def __init__(self, library: "Library"):
        self.library = library

    @staticmethod
    def _settings(c):
        row = c.execute("""SELECT s.* FROM training_settings s JOIN training_state t
            ON t.revision=s.revision WHERE t.singleton=1""").fetchone()
        return row["revision"], TrainingPlan.model_validate_json(row["plan_json"])

    def settings(self) -> dict:
        with self.library.db.connect() as c:
            revision, plan = self._settings(c)
        return {
            "revision": revision,
            "plan": plan.model_dump(mode="json"),
            "method_version": TRAINING_VERSION,
        }

    def history(self) -> list[dict]:
        with self.library.db.connect() as c:
            rows = c.execute("SELECT * FROM training_settings ORDER BY revision").fetchall()
        return [
            {
                "revision": r["revision"],
                "created_at": r["created_at"],
                "plan": json.loads(r["plan_json"]),
            }
            for r in rows
        ]

    def enqueue(self, c, id_: str, rerun: bool = False) -> str | None:
        row = c.execute(
            "SELECT stream_hash,metadata_revision,deleted_at FROM activities WHERE id=?", (id_,)
        ).fetchone()
        if row is None or row["deleted_at"]:
            return None
        revision = c.execute("SELECT revision FROM training_state WHERE singleton=1").fetchone()[0]
        key = f"training:{id_}:{row['stream_hash']}:{row['metadata_revision']}:{revision}:{TRAINING_VERSION}"
        return enqueue(c, "training", key, {"activity_id": id_}, rerun)

    def enqueue_missing(self):
        # Migrated libraries need a first training pass; repeated startups are idempotent.
        with self.library.db.transaction() as c:
            revision, _ = self._settings(c)
            rows = c.execute(
                """SELECT a.id FROM activities a LEFT JOIN activity_training t ON t.activity_id=a.id
                WHERE a.deleted_at IS NULL AND (t.activity_id IS NULL OR t.settings_revision!=? OR
                t.method_version!=? OR t.stream_hash!=a.stream_hash OR t.metadata_revision!=a.metadata_revision)""",
                (revision, TRAINING_VERSION),
            ).fetchall()
            for row in rows:
                self.enqueue(c, row["id"])

    def update_settings(self, body: TrainingSettingsInput) -> dict:
        with self.library.db.transaction() as c:
            revision, previous = self._settings(c)
            if revision != body.expected_revision:
                raise ConflictError("Training settings changed; reload before editing")
            if previous == body.plan:
                return {"revision": revision, "changed": False, "queued": 0}
            revision += 1
            c.execute(
                "INSERT INTO training_settings VALUES (?,?,?)",
                (revision, body.plan.model_dump_json(), now_iso()),
            )
            c.execute("UPDATE training_state SET revision=? WHERE singleton=1", (revision,))
            c.execute("DELETE FROM activity_training")
            rows = c.execute("SELECT id FROM activities WHERE deleted_at IS NULL").fetchall()
            for row in rows:
                self.enqueue(c, row["id"], rerun=True)
        return {"revision": revision, "changed": True, "queued": len(rows)}

    def calculate_activity(self, id_: str):
        row, source = self.library.activity(id_, include_deleted=True)
        if row["deleted_at"]:
            return
        with self.library.db.connect() as c:
            revision, plan = self._settings(c)
        result = calculate_load(effective_activity(source, row), plan)
        with self.library.db.transaction() as c:
            fresh = c.execute(
                "SELECT stream_hash,metadata_revision,deleted_at FROM activities WHERE id=?", (id_,)
            ).fetchone()
            current_revision = c.execute(
                "SELECT revision FROM training_state WHERE singleton=1"
            ).fetchone()[0]
            if (
                fresh["deleted_at"]
                or fresh["stream_hash"] != row["stream_hash"]
                or fresh["metadata_revision"] != row["metadata_revision"]
                or current_revision != revision
            ):
                return
            c.execute(
                """INSERT INTO activity_training VALUES (?,?,?,?,?,?,?) ON CONFLICT(activity_id)
                DO UPDATE SET stream_hash=excluded.stream_hash,metadata_revision=excluded.metadata_revision,
                settings_revision=excluded.settings_revision,method_version=excluded.method_version,
                result_json=excluded.result_json,computed_at=excluded.computed_at""",
                (
                    id_,
                    row["stream_hash"],
                    row["metadata_revision"],
                    revision,
                    TRAINING_VERSION,
                    result.model_dump_json(),
                    now_iso(),
                ),
            )

    @staticmethod
    def _is_current(row, revision: int) -> bool:
        return bool(
            row["result_json"]
            and row["settings_revision"] == revision
            and row["method_version"] == TRAINING_VERSION
            and row["result_stream"] == row["stream_hash"]
            and row["result_metadata"] == row["metadata_revision"]
        )

    @staticmethod
    def _rows(c, id_: str | None = None, sport: str | None = None):
        return c.execute(
            """SELECT a.id,a.start,a.sport,a.stream_hash,a.metadata_revision,
            t.result_json,t.settings_revision,t.method_version,t.stream_hash AS result_stream,
            t.metadata_revision AS result_metadata,t.computed_at
            FROM activities a LEFT JOIN activity_training t ON t.activity_id=a.id
            WHERE a.deleted_at IS NULL AND (? IS NULL OR a.id=?) AND (? IS NULL OR a.sport=?)
            ORDER BY a.start,a.id""",
            (id_, id_, sport, sport),
        ).fetchall()

    def activity_result(self, id_: str) -> dict:
        with self.library.db.connect() as c:
            c.execute("BEGIN")
            revision, _ = self._settings(c)
            rows = self._rows(c, id_)
        if not rows:
            raise KeyError("Activity not found")
        row = rows[0]
        ready = self._is_current(row, revision)
        return {
            "activity_id": id_,
            "state": "ready" if ready else "pending",
            "settings_revision": revision,
            "input": {
                "stream_hash": row["stream_hash"],
                "metadata_revision": row["metadata_revision"],
                "method_version": TRAINING_VERSION,
            },
            "result": json.loads(row["result_json"]) if ready else None,
        }

    def series(self, start: date | None, end: date, sport: str | None = None) -> dict:
        with self.library.db.connect() as c:
            c.execute("BEGIN")
            revision, plan = self._settings(c)
            rows = self._rows(c, sport=sport)
        zone = ZoneInfo(plan.timezone)
        entries = []
        pending = 0
        for row in rows:
            day = (
                datetime.fromisoformat(row["start"]).astimezone(zone).date()
                if row["start"]
                else None
            )
            load = None
            if self._is_current(row, revision):
                load = json.loads(row["result_json"])["load"]
            else:
                pending += 1
            entries.append((day, load))
        result = daily_series(entries, start, end, plan)
        return result | {
            "settings_revision": revision,
            "sport": sport,
            "pending_activity_count": pending,
            "fitness_days": plan.fitness_days,
            "fatigue_days": plan.fatigue_days,
        }
