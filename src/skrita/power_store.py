"""Persistence, jobs and library-wide queries for power analysis."""

import json
from collections import Counter
from datetime import date, datetime
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

from skrita.jobs import enqueue, now_iso
from skrita.metadata import ConflictError
from skrita.power import (
    FTP_TEST_FRACTION,
    FTP_TEST_S,
    POWER_VERSION,
    SPORT_GROUPS,
    FtpProfile,
    PowerMeasurement,
    PowerPlan,
    PowerSettingsInput,
    apply_ftp,
    measure_power,
)
from skrita.training_store import TrainingStore

if TYPE_CHECKING:
    from skrita.library import Library


class PowerStore:
    def __init__(self, library: "Library"):
        self.library = library

    # Settings: append-only revisions. Zones, intensity and load are derived at
    # read time, so an FTP edit needs no reprocessing.

    @staticmethod
    def _settings(c) -> tuple[int, PowerPlan]:
        row = c.execute("""SELECT s.* FROM power_settings s JOIN power_state t
            ON t.revision=s.revision WHERE t.singleton=1""").fetchone()
        return row["revision"], PowerPlan.model_validate_json(row["plan_json"])

    def settings(self) -> dict:
        with self.library.db.connect() as c:
            revision, plan = self._settings(c)
        return {
            "revision": revision,
            "plan": plan.model_dump(mode="json"),
            "method_version": POWER_VERSION,
        }

    def history(self) -> list[dict]:
        with self.library.db.connect() as c:
            rows = c.execute("SELECT * FROM power_settings ORDER BY revision").fetchall()
        return [
            {
                "revision": r["revision"],
                "created_at": r["created_at"],
                "plan": json.loads(r["plan_json"]),
            }
            for r in rows
        ]

    def update_settings(self, body: PowerSettingsInput) -> dict:
        with self.library.db.transaction() as c:
            revision, previous = self._settings(c)
            if revision != body.expected_revision:
                raise ConflictError("Power settings changed; reload before editing")
            if previous == body.plan:
                return {"revision": revision, "changed": False}
            return self._save(c, revision, body.plan)

    def set_ftp(self, profile: FtpProfile) -> dict:
        """Add one dated FTP, replacing the same group's value on that date."""
        with self.library.db.transaction() as c:
            revision, previous = self._settings(c)
            key = (profile.group, profile.effective_from)
            kept = [p for p in previous.profiles if (p.group, p.effective_from) != key]
            plan = PowerPlan(**(previous.model_dump() | {"profiles": [*kept, profile]}))
            if previous == plan:
                return {"revision": revision, "changed": False}
            return self._save(c, revision, plan)

    def replace_profiles(self, profiles: list[FtpProfile]) -> dict:
        """Replace every dated FTP, keeping zones and coverage settings."""
        with self.library.db.transaction() as c:
            revision, previous = self._settings(c)
            plan = PowerPlan(**(previous.model_dump() | {"profiles": profiles}))
            if previous == plan:
                return {"revision": revision, "changed": False}
            return self._save(c, revision, plan)

    @staticmethod
    def _save(c, revision: int, plan: PowerPlan) -> dict:
        revision += 1
        c.execute(
            "INSERT INTO power_settings VALUES (?,?,?)",
            (revision, plan.model_dump_json(), now_iso()),
        )
        c.execute("UPDATE power_state SET revision=? WHERE singleton=1", (revision,))
        return {"revision": revision, "changed": True}

    # Jobs

    def enqueue(self, c, id_: str, force: bool = False) -> str | None:
        """Queue a measurement unless a current one exists.

        Renames, sport edits and segment changes cannot alter it.
        """
        row = c.execute(
            """SELECT a.stream_hash,a.deleted_at,p.stream_hash AS measured,p.method_version
            FROM activities a LEFT JOIN activity_power p ON p.activity_id=a.id WHERE a.id=?""",
            (id_,),
        ).fetchone()
        if row is None or row["deleted_at"]:
            return None
        current = row["measured"] == row["stream_hash"] and row["method_version"] == POWER_VERSION
        if current and not force:
            return None
        key = f"power:{id_}:{row['stream_hash']}:{POWER_VERSION}"
        return enqueue(c, "power", key, {"activity_id": id_}, rerun=True)

    def enqueue_missing(self):
        # Unlike enqueue(), a permanently failed job is not retried on every start.
        with self.library.db.transaction() as c:
            rows = c.execute(
                """SELECT a.id,a.stream_hash FROM activities a
                LEFT JOIN activity_power p ON p.activity_id=a.id
                WHERE a.deleted_at IS NULL AND (p.activity_id IS NULL OR
                p.stream_hash!=a.stream_hash OR p.method_version!=?)""",
                (POWER_VERSION,),
            ).fetchall()
            for row in rows:
                enqueue(
                    c,
                    "power",
                    f"power:{row['id']}:{row['stream_hash']}:{POWER_VERSION}",
                    {"activity_id": row["id"]},
                )

    def calculate_activity(self, id_: str):
        row, activity = self.library.activity(id_, include_deleted=True)
        if row["deleted_at"]:
            return
        result = measure_power(activity)
        with self.library.db.transaction() as c:
            fresh = c.execute(
                "SELECT stream_hash,deleted_at FROM activities WHERE id=?", (id_,)
            ).fetchone()
            if fresh["deleted_at"] or fresh["stream_hash"] != row["stream_hash"]:
                return
            c.execute(
                "INSERT OR REPLACE INTO activity_power VALUES (?,?,?,?,?,?)",
                (
                    id_,
                    row["stream_hash"],
                    POWER_VERSION,
                    int(bool(result.power_seconds)),
                    result.model_dump_json(),
                    now_iso(),
                ),
            )

    # Queries: stored results from one read snapshot

    def activity_result(self, id_: str) -> dict:
        with self.library.db.connect() as c:
            c.execute("BEGIN")
            revision, plan = self._settings(c)
            _, training = TrainingStore._settings(c)
            row = c.execute(
                """SELECT a.sport,a.start,a.stream_hash,p.result_json,
                p.stream_hash AS measured,p.method_version
                FROM activities a LEFT JOIN activity_power p ON p.activity_id=a.id
                WHERE a.id=? AND a.deleted_at IS NULL""",
                (id_,),
            ).fetchone()
            job = c.execute(
                "SELECT status FROM jobs WHERE dedupe_key=?",
                (f"power:{id_}:{row['stream_hash']}:{POWER_VERSION}",) if row else ("",),
            ).fetchone()
        if row is None:
            raise KeyError("Activity not found")
        ready = row["measured"] == row["stream_hash"] and row["method_version"] == POWER_VERSION
        result = None
        if ready:
            measured = PowerMeasurement.model_validate_json(row["result_json"])
            day = _local_day(row["start"], ZoneInfo(training.timezone))
            derived = apply_ftp(measured, row["sport"], day, plan)
            result = measured.model_dump(mode="json", exclude={"power_seconds", "version"})
            result |= derived | {"warnings": [*measured.warnings, *derived["warnings"]]}
        failed = job is not None and job["status"] == "failed"
        return {
            "activity_id": id_,
            "state": "ready" if ready else "failed" if failed else "pending",
            "method_version": POWER_VERSION,
            "settings_revision": revision,
            "result": result,
        }

    def _library(self, sport: str | None, timezone: str | None):
        """Current power rows of one effective sport, oldest first.

        Sports are never pooled. Without a choice, use the sport with the most
        power recordings (ties alphabetical).
        """
        with self.library.db.connect() as c:
            c.execute("BEGIN")
            _, plan = self._settings(c)
            _, training = TrainingStore._settings(c)
            name = timezone or training.timezone
            zone = ZoneInfo(name)
            current = "a.deleted_at IS NULL AND p.stream_hash=a.stream_hash AND p.method_version=?"
            counts = Counter(
                {
                    r["sport"]: r["count"]
                    for r in c.execute(
                        f"""SELECT a.sport,count(*) AS count FROM activities a
                        JOIN activity_power p ON p.activity_id=a.id
                        WHERE p.has_power=1 AND {current} GROUP BY a.sport""",
                        (POWER_VERSION,),
                    )
                }
            )
            pending = c.execute(
                f"""SELECT count(*) FROM activities a WHERE a.deleted_at IS NULL AND NOT EXISTS
                (SELECT 1 FROM activity_power p WHERE p.activity_id=a.id AND {current})""",
                (POWER_VERSION,),
            ).fetchone()[0]
            ordered = sorted(counts.items(), key=lambda item: (-item[1], item[0]))
            sport = sport or (ordered[0][0] if ordered else None)
            # A reviewed-out power record marks that recording's power as wrong,
            # and a spike contaminates neighbouring durations too.
            rows = c.execute(
                f"""SELECT a.id,a.name,a.start,json_extract(p.result_json,'$.curve') AS curve,
                json_extract(p.result_json,'$.warnings') AS warnings,
                EXISTS (SELECT 1 FROM record_reviews r WHERE r.activity_id=a.id
                    AND r.kind='power' AND r.excluded=1) AS excluded
                FROM activities a JOIN activity_power p ON p.activity_id=a.id
                WHERE p.has_power=1 AND a.sport=? AND {current} ORDER BY a.start,a.id""",
                (sport, POWER_VERSION),
            ).fetchall()
        activities = []
        for row in rows:
            activities.append(
                {
                    "id": row["id"],
                    "name": row["name"],
                    "day": _local_day(row["start"], zone),
                    "curve": json.loads(row["curve"]),
                    "usable": not row["excluded"]
                    and "implausible_power" not in json.loads(row["warnings"]),
                }
            )
        common = {
            "method_version": POWER_VERSION,
            "timezone": name,
            "sport": sport,
            "group": SPORT_GROUPS.get(sport),
            "sports": [{"sport": key, "count": count} for key, count in ordered],
            "pending_activity_count": pending,
        }
        return common, activities, plan

    def curve(
        self,
        sport: str | None = None,
        start: date | None = None,
        end: date | None = None,
        timezone: str | None = None,
    ) -> dict:
        """Best mean power per duration among one sport's local start dates."""
        if start and end and end < start:
            raise ValueError("Choose an ordered date range")
        common, activities, _ = self._library(sport, timezone)
        inside = [
            a
            for a in activities
            if (start is None or a["day"] and a["day"] >= start)
            and (end is None or a["day"] and a["day"] <= end)
        ]
        usable = [a for a in inside if a["usable"]]
        best: dict[int, dict] = {}
        for activity in usable:  # oldest first, so ties keep the earliest
            for point in activity["curve"]:
                held = best.get(point["duration_s"])
                if held is None or point["power_w"] > held["power_w"]:
                    best[point["duration_s"]] = point | {
                        "activity_id": activity["id"],
                        "activity_name": activity["name"],
                        "date": activity["day"].isoformat() if activity["day"] else None,
                    }
        return common | {
            "start": start.isoformat() if start else None,
            "end": end.isoformat() if end else None,
            "activity_count": len(usable),
            "excluded_activity_count": len(inside) - len(usable),
            "points": [best[key] for key in sorted(best)],
        }

    def ftp_history(self, sport: str | None = None, timezone: str | None = None) -> dict:
        """Configured FTP beside monthly estimates, which are never applied."""
        common, activities, plan = self._library(sport, timezone)
        months: dict[str, dict] = {}
        for activity in activities:
            point = next((p for p in activity["curve"] if p["duration_s"] == FTP_TEST_S), None)
            if not activity["usable"] or activity["day"] is None or point is None:
                continue
            month = activity["day"].isoformat()[:7]
            if month not in months or point["power_w"] > months[month]["best_power_w"]:
                months[month] = {
                    "month": month,
                    "date": activity["day"].isoformat(),
                    "activity_id": activity["id"],
                    "activity_name": activity["name"],
                    "best_power_w": point["power_w"],
                    "estimated_ftp_w": point["power_w"] * FTP_TEST_FRACTION,
                }
        return common | {
            "configured": [
                {"effective_from": p.effective_from.isoformat(), "ftp_w": p.ftp_w}
                for p in plan.profiles
                if p.group == common["group"]
            ],
            "estimate_method": "best_1200_s_times_0.95",
            "estimates": [months[key] for key in sorted(months)],
        }


def _local_day(start: str | None, zone: ZoneInfo) -> date | None:
    return datetime.fromisoformat(start).astimezone(zone).date() if start else None
