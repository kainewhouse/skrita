"""Dated FTP and heart-rate profiles from the owner's own Garmin data.

FTP: the value the watch had stored when each activity was recorded, read from
the archived FIT file. Resting heart rate: Garmin's daily value. Both are
Garmin's results, imported with their dates; nothing here estimates physiology.
"""

import struct
from collections.abc import Iterable
from datetime import date, datetime, timedelta
from statistics import median
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

from skrita.jobs import enqueue, now_iso
from skrita.power import SPORT_GROUPS, FtpProfile
from skrita.training import HeartRateProfile, TrainingPlan, TrainingSettingsInput

if TYPE_CHECKING:
    from skrita.library import Library

READER_VERSION = "1.0.0"
RESTING_WINDOW_DAYS = 28
RESTING_MINIMUM_DAYS = 7
PLAUSIBLE_RESTING = (25, 120)
PLAUSIBLE_FTP = (50, 700)

# Global message -> field number -> name. Profile: zones_target (7), session (18).
_FIELDS = {
    7: {1: "maximum_bpm", 2: "threshold_bpm", 3: "ftp_w"},
    18: {45: "session_ftp_w"},
}


def read_thresholds(data: bytes) -> dict[str, float | None]:
    """Read threshold settings without decoding records (about 100x faster).

    Walks the FIT message framing and keeps the last valid value of each field.
    zones_target is preferred; older watches only wrote the session's FTP.
    """
    if len(data) < 12 or data[8:12] != b".FIT":
        return {"ftp_w": None, "threshold_bpm": None, "maximum_bpm": None}
    position = data[0]
    end = min(len(data), position + struct.unpack_from("<I", data, 4)[0])
    definitions: dict[int, tuple[int, int, list[tuple[int, int, int, str]]]] = {}
    found: dict[str, float] = {}
    try:
        while position < end:
            header = data[position]
            position += 1
            if not header & 0x80 and header & 0x40:  # definition message
                order = ">" if data[position + 1] else "<"
                message = struct.unpack_from(order + "H", data, position + 2)[0]
                count = data[position + 4]
                position += 5
                wanted, offset, fields = _FIELDS.get(message, {}), 0, []
                for _ in range(count):
                    number, size = data[position], data[position + 1]
                    if number in wanted and size in (1, 2):
                        fields.append((offset, size, number, order))
                    offset += size
                    position += 3
                if header & 0x20:  # developer fields
                    count = data[position]
                    position += 1
                    for _ in range(count):
                        offset += data[position + 1]
                        position += 3
                definitions[header & 0x0F] = (message, offset, fields)
                continue
            # A compressed-timestamp header stores the local type in bits 5-6.
            message, size, fields = definitions[
                (header >> 5) & 0x03 if header & 0x80 else header & 0x0F
            ]
            for offset, width, number, order in fields:
                raw = data[position + offset : position + offset + width]
                value = int.from_bytes(raw, "big" if order == ">" else "little")
                if value and value != (1 << 8 * width) - 1:  # 0 and all-ones mean "not set"
                    found[_FIELDS[message][number]] = float(value)
            position += size
    except (IndexError, KeyError, struct.error):
        pass  # truncated file: keep what was read before the damage
    ftp = found.get("ftp_w") or found.get("session_ftp_w")
    return {
        "ftp_w": ftp if ftp and PLAUSIBLE_FTP[0] <= ftp <= PLAUSIBLE_FTP[1] else None,
        "threshold_bpm": found.get("threshold_bpm"),
        "maximum_bpm": found.get("maximum_bpm"),
    }


def ftp_changes(values: Iterable[tuple[date, float]], group: str) -> list[FtpProfile]:
    """Collapse per-activity values (oldest first) to the days the value changed."""
    by_day = dict(values)  # the last activity of a day decides
    profiles: list[FtpProfile] = []
    for day in sorted(by_day):
        if not profiles or profiles[-1].ftp_w != by_day[day]:
            profiles.append(FtpProfile(effective_from=day, group=group, ftp_w=by_day[day]))
    return profiles


def resting_profiles(
    daily: dict[date, float], maximum_bpm: float, today: date
) -> list[HeartRateProfile]:
    """One profile per month: the median of the 28 days before its first day.

    Only earlier days are used, so a published month never changes later, and a
    single bad night barely moves it. A month with fewer than seven values gets
    no profile, so the previous one stays in force.
    """
    if not daily:
        return []
    profiles: list[HeartRateProfile] = []
    month = min(daily).replace(day=1)
    while month <= today:
        values = [
            daily[day]
            for offset in range(1, RESTING_WINDOW_DAYS + 1)
            if (day := month - timedelta(days=offset)) in daily
        ]
        if len(values) >= RESTING_MINIMUM_DAYS:
            resting = round(median(values))
            if not profiles or profiles[-1].resting_bpm != resting:
                profiles.append(
                    HeartRateProfile(
                        effective_from=month, resting_bpm=resting, maximum_bpm=maximum_bpm
                    )
                )
        month = (month + timedelta(days=32)).replace(day=1)
    return profiles


class PhysiologyStore:
    def __init__(self, library: "Library"):
        self.library = library

    def enqueue_missing(self):
        with self.library.db.transaction() as c:
            rows = c.execute(
                """SELECT i.hash FROM imports i LEFT JOIN device_thresholds t ON t.import_hash=i.hash
                WHERE i.status='ready' AND i.format='fit'
                AND (t.import_hash IS NULL OR t.reader_version!=?)""",
                (READER_VERSION,),
            ).fetchall()
            for row in rows:
                self.enqueue(c, row["hash"])

    @staticmethod
    def enqueue(c, import_hash: str):
        key = f"thresholds:{import_hash}:{READER_VERSION}"
        enqueue(c, "thresholds", key, {"hash": import_hash})

    def read_import(self, import_hash: str):
        with self.library.db.connect() as c:
            row = c.execute("SELECT * FROM imports WHERE hash=?", (import_hash,)).fetchone()
        if row is None or row["format"] != "fit":
            return
        found = read_thresholds(self.library.archive.resolve(row["original_path"]).read_bytes())
        with self.library.db.transaction() as c:
            c.execute(
                "INSERT OR REPLACE INTO device_thresholds VALUES (?,?,?,?,?,?)",
                (
                    import_hash,
                    READER_VERSION,
                    found["ftp_w"],
                    found["threshold_bpm"],
                    found["maximum_bpm"],
                    now_iso(),
                ),
            )

    # Daily resting heart rate

    def store_resting(self, rows: dict[date, float | None], requested_from: date | None = None):
        low, high = PLAUSIBLE_RESTING
        with self.library.db.transaction() as c:
            c.executemany(
                """INSERT INTO daily_resting_hr VALUES (?,?,?) ON CONFLICT(day) DO UPDATE SET
                resting_bpm=excluded.resting_bpm,fetched_at=excluded.fetched_at""",
                [
                    (day.isoformat(), v if v is not None and low <= v <= high else None, now_iso())
                    for day, v in rows.items()
                ],
            )
            if requested_from:
                c.execute(
                    """UPDATE physiology_state SET resting_from=
                    min(coalesce(resting_from,?1),?1) WHERE singleton=1""",
                    (requested_from.isoformat(),),
                )

    def resting_start(self, today: date, overlap_days: int) -> date:
        """First day to request: all history once, then a short overlap.

        Asks again from the beginning when older activities arrive. Garmin
        returns nothing for years before the watch, so the requested start is
        remembered instead of the oldest stored day.
        """
        with self.library.db.connect() as c:
            first = c.execute(
                "SELECT min(start) FROM activities WHERE deleted_at IS NULL"
            ).fetchone()[0]
            newest = c.execute("SELECT max(day) FROM daily_resting_hr").fetchone()[0]
            asked = c.execute("SELECT resting_from FROM physiology_state").fetchone()[0]
        first_day = date.fromisoformat(first[:10]) if first else today
        if newest is None or asked is None or first_day.isoformat() < asked:
            return min(first_day, today)
        return min(date.fromisoformat(newest), today) - timedelta(days=overlap_days)

    # Suggested and applied profiles

    def state(self) -> dict:
        with self.library.db.connect() as c:
            row = c.execute("SELECT * FROM physiology_state WHERE singleton=1").fetchone()
        return {"auto": bool(row["auto"]), "maximum_bpm": row["maximum_bpm"]}

    def _inputs(self) -> tuple[dict[str, list[FtpProfile]], dict[date, float]]:
        zone = ZoneInfo(self.library.training.settings()["plan"]["timezone"])
        with self.library.db.connect() as c:
            c.execute("BEGIN")
            activities = c.execute(
                """SELECT a.start,a.sport,t.ftp_w FROM activities a
                JOIN device_thresholds t ON t.import_hash=a.import_hash
                WHERE a.deleted_at IS NULL AND a.start IS NOT NULL AND t.ftp_w IS NOT NULL
                ORDER BY a.start,a.id"""
            ).fetchall()
            resting = c.execute(
                "SELECT day,resting_bpm FROM daily_resting_hr WHERE resting_bpm IS NOT NULL"
            ).fetchall()
        values: dict[str, list[tuple[date, float]]] = {"cycling": [], "running": []}
        for row in activities:
            group = SPORT_GROUPS.get(row["sport"])
            if group:
                values[group].append((_day(row["start"], zone), row["ftp_w"]))
        return (
            {group: ftp_changes(rows, group) for group, rows in values.items()},
            {date.fromisoformat(r["day"]): r["resting_bpm"] for r in resting},
        )

    def suggestion(self, maximum_bpm: float | None = None, today: date | None = None) -> dict:
        maximum_bpm = maximum_bpm or self.state()["maximum_bpm"]
        ftp, daily = self._inputs()
        today = today or date.today()
        heart = resting_profiles(daily, maximum_bpm, today) if maximum_bpm else []
        recent = [v for d, v in daily.items() if 0 <= (today - d).days < RESTING_WINDOW_DAYS]
        return {
            **self.state(),
            "maximum_bpm": maximum_bpm,
            "ftp": {g: [p.model_dump(mode="json") for p in rows] for g, rows in ftp.items()},
            "heart_rate": [p.model_dump(mode="json") for p in heart],
            "resting_days": len(daily),
            "resting_recent_median": median(recent) if recent else None,
        }

    def apply(
        self,
        maximum_bpm: float | None = None,
        auto: bool | None = None,
        today: date | None = None,
        append_only: bool = False,
    ) -> dict:
        """Save the Garmin-derived profiles as new settings revisions.

        Replaces all FTP and heart-rate profiles; earlier revisions stay in the
        settings history. ``append_only`` keeps every existing profile and adds
        only later ones, so automatic updates never undo a manual entry.
        """
        suggestion = self.suggestion(maximum_bpm, today)
        changes = {"power": {"changed": False}, "training": {"changed": False}}
        ftp = suggestion["ftp"]
        if append_only:
            existing = self.library.power.settings()["plan"]["profiles"]
            ftp = {g: _later([p for p in existing if p["group"] == g], ftp[g]) for g in ftp}
            suggestion["heart_rate"] = _later(
                self.library.training.settings()["plan"]["profiles"], suggestion["heart_rate"]
            )
        profiles = [p for rows in ftp.values() for p in rows]
        if profiles:
            changes["power"] = self.library.power.replace_profiles(
                [FtpProfile(**p) for p in profiles]
            )
        if suggestion["heart_rate"]:
            current = self.library.training.settings()
            plan = TrainingPlan(**(current["plan"] | {"profiles": suggestion["heart_rate"]}))
            changes["training"] = self.library.training.update_settings(
                TrainingSettingsInput(expected_revision=current["revision"], plan=plan)
            )
        with self.library.db.transaction() as c:
            c.execute(
                """UPDATE physiology_state SET auto=coalesce(?,auto),
                maximum_bpm=coalesce(?,maximum_bpm),checked_at=? WHERE singleton=1""",
                (None if auto is None else int(auto), maximum_bpm, now_iso()),
            )
        return changes | self.state()

    def maybe_apply(self) -> dict | None:
        """After a sync: keep profiles current if the owner turned that on."""
        return self.apply(append_only=True) if self.state()["auto"] else None


def _later(existing: list[dict], suggested: list[dict]) -> list[dict]:
    newest = max((p["effective_from"] for p in existing), default="")
    return [*existing, *(p for p in suggested if p["effective_from"] > newest)]


def _day(start: str, zone: ZoneInfo) -> date:
    return datetime.fromisoformat(start).astimezone(zone).date()
