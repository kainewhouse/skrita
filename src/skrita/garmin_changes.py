"""Find where Garmin and the library disagree after import, and let the owner decide.

Skrita only detects and reports. Three kinds of change are tracked per Garmin
activity (table ``provider_changes``):

- ``deleted``: the activity is gone from a complete listing of Garmin's list.
- ``sport``: Garmin's activity type is clearly a different sport than Skrita's.
- ``edited``: Garmin's start time, distance or duration changed after import.

Name changes are ignored on purpose. Accepting a change is a separate, explicit
step; accepting a deletion is the library's reversible tombstone (originals are
kept).
"""

import json
import logging
from collections.abc import Iterable

from skrita.jobs import now_iso
from skrita.library import Library
from skrita.metadata import ConflictError, MetadataPatch

log = logging.getLogger(__name__)
PROVIDER, ACCOUNT = "garmin", "personal"
KINDS = ("deleted", "sport", "edited")
ACTIONS = ("accept", "ignore")
MISSING_FLOOR = 5  # a listing may lack this many known activities, or MISSING_SHARE of them
MISSING_SHARE = 0.05
START_TOLERANCE_MS = 1000
DISTANCE_TOLERANCE = (10.0, 0.005)  # metres, share of Garmin's value; the larger applies
DURATION_TOLERANCE = (5.0, 0.005)  # seconds, share

# Garmin activityType.typeKey -> (sport family, Skrita sport to suggest or None).
# Anything not listed is unknown and never produces a sport change.
_RUN = {
    "running": "running",
    "trail_running": "running",
    "track_running": "running",
    "ultra_run": "running",
    "treadmill_running": "indoor_running",
    "indoor_running": "indoor_running",
    "virtual_run": "indoor_running",
}
_CYCLE = {
    "cycling": "cycling",
    "road_biking": "cycling",
    "mountain_biking": "cycling",
    "gravel_cycling": "cycling",
    "cyclocross": "cycling",
    "bmx": "cycling",
    "recumbent_cycling": "cycling",
    "track_cycling": "cycling",
    "downhill_biking": "cycling",
    "indoor_cycling": "indoor_cycling",
    "virtual_ride": "indoor_cycling",
    "e_bike_fitness": "e_cycling",
    "e_bike_mountain": "e_cycling",
    "e_enduro_mtb": "e_cycling",
}
_ALPINE = {
    "alpine_skiing": "alpine_skiing",
    "resort_skiing": "alpine_skiing",
    "backcountry_skiing": "alpine_skiing",
    "resort_skiing_snowboarding": "alpine_skiing",
    "resort_skiing_snowboarding_ws": "alpine_skiing",
    "backcountry_skiing_snowboarding": "alpine_skiing",
    "backcountry_skiing_snowboarding_ws": "alpine_skiing",
    "snowboarding": "snowboarding",
    "backcountry_snowboarding": "snowboarding",
}
_NORDIC = {
    "cross_country_skiing": "cross_country_skiing",
    "cross_country_skiing_ws": "cross_country_skiing",
    "skate_skiing_ws": "cross_country_skiing",
}
# Walking and hiking share a family: the two are too easily mixed up to call a mismatch.
_WALK = {
    "walking": "walking",
    "casual_walking": "walking",
    "speed_walking": "walking",
    "hiking": "hiking",
}
_SWIM = {"swimming": "swimming", "lap_swimming": "swimming", "open_water_swimming": "swimming"}
_ROW = {"rowing": "rowing", "indoor_rowing": "indoor_rowing"}
_SNOWSHOE = {"snow_shoe": "snowshoeing", "snowshoeing": "snowshoeing"}
# No Skrita sport exists for these, so nothing is suggested.
_MOTOR = {"motorcycling": None, "motorcycling_v2": None, "atv": None}

GARMIN_TYPES: dict[str, tuple[str, str | None]] = {}
for _family, _table in (
    ("running", _RUN),
    ("cycling", _CYCLE),
    ("alpine", _ALPINE),
    ("nordic", _NORDIC),
    ("walking", _WALK),
    ("swimming", _SWIM),
    ("rowing", _ROW),
    ("snowshoeing", _SNOWSHOE),
    ("motor", _MOTOR),
):
    for _key, _sport in _table.items():
        GARMIN_TYPES[_key] = (_family, _sport)

# Skrita's own sport values (metadata.SPORTS and decoder output) -> family.
SKRITA_FAMILIES = {
    "running": "running",
    "indoor_running": "running",
    "cycling": "cycling",
    "indoor_cycling": "cycling",
    "e_cycling": "cycling",
    "walking": "walking",
    "hiking": "walking",
    "swimming": "swimming",
    "rowing": "rowing",
    "indoor_rowing": "rowing",
    "cross_country_skiing": "nordic",
    "alpine_skiing": "alpine",
    "snowboarding": "alpine",
    "snowshoeing": "snowshoeing",
}


def garmin_type_key(item: dict) -> str | None:
    value = (item.get("activityType") or {}).get("typeKey")
    return value if isinstance(value, str) else None


def sport_change(skrita_sport: str | None, item: dict) -> dict | None:
    """Detail of a sport mismatch, or None when the sports agree or either is unclear."""
    key = garmin_type_key(item)
    ours = SKRITA_FAMILIES.get((skrita_sport or "").lower())
    theirs = GARMIN_TYPES.get(key or "")
    if ours is None or theirs is None or ours == theirs[0]:
        return None
    return {"skrita_sport": skrita_sport, "garmin_type": key, "suggested_sport": theirs[1]}


def _shape(item: dict) -> dict:
    """The few summary fields whose change means the recording itself was edited."""
    from skrita.providers.garmin import GarminProvider

    started = GarminProvider.started(item)

    def num(name):
        value = item.get(name)
        return float(value) if isinstance(value, (int, float)) else None

    return {
        "start_ms": int(started.timestamp() * 1000) if started else None,
        "distance_m": num("distance"),
        "duration_s": num("duration"),
    }


def _differs(a: float | None, b: float | None, tolerance: tuple[float, float]) -> bool:
    if a is None or b is None:
        return False
    return abs(a - b) > max(tolerance[0], tolerance[1] * max(abs(a), abs(b)))


def edit_differs(before: dict, after: dict) -> bool:
    if (
        before["start_ms"] is not None
        and after["start_ms"] is not None
        and abs(before["start_ms"] - after["start_ms"]) > START_TOLERANCE_MS
    ):
        return True
    return _differs(before["distance_m"], after["distance_m"], DISTANCE_TOLERANCE) or _differs(
        before["duration_s"], after["duration_s"], DURATION_TOLERANCE
    )


class ChangeStore:
    def __init__(self, library: Library):
        self.library = library

    # -- recording -----------------------------------------------------------------

    def _record(self, c, external_id: str, kind: str, detail: dict) -> bool:
        """Open a change. An ignored or accepted one stays closed unless its detail differs."""
        text = json.dumps(detail, sort_keys=True)
        row = c.execute(
            """SELECT detail_json,resolved_at,resolution FROM provider_changes
            WHERE provider=? AND account=? AND external_id=? AND kind=?""",
            (PROVIDER, ACCOUNT, external_id, kind),
        ).fetchone()
        if row is None:
            c.execute(
                "INSERT INTO provider_changes VALUES (?,?,?,?,?,?,NULL,NULL)",
                (PROVIDER, ACCOUNT, external_id, kind, text, now_iso()),
            )
            return True
        if row["resolved_at"] is None:
            if row["detail_json"] != text:
                c.execute(
                    """UPDATE provider_changes SET detail_json=? WHERE provider=? AND account=?
                    AND external_id=? AND kind=?""",
                    (text, PROVIDER, ACCOUNT, external_id, kind),
                )
            return False
        reopen = (
            row["detail_json"] != text
            or row["resolution"] == "cleared"
            or (row["resolution"] == "accepted" and kind != "edited")
        )
        if reopen:
            c.execute(
                """UPDATE provider_changes SET detail_json=?,detected_at=?,resolved_at=NULL,
                resolution=NULL WHERE provider=? AND account=? AND external_id=? AND kind=?""",
                (text, now_iso(), PROVIDER, ACCOUNT, external_id, kind),
            )
        return reopen

    @staticmethod
    def _clear(c, external_id: str, kind: str):
        c.execute(
            """UPDATE provider_changes SET resolved_at=?,resolution='cleared'
            WHERE provider=? AND account=? AND external_id=? AND kind=? AND resolved_at IS NULL""",
            (now_iso(), PROVIDER, ACCOUNT, external_id, kind),
        )

    def _live_activities(self, c, external_id: str) -> list:
        return c.execute(
            """SELECT a.id,a.sport FROM sources s JOIN activities a ON a.import_hash=s.import_hash
            WHERE s.provider=? AND s.account=? AND s.external_id=? AND a.deleted_at IS NULL
            ORDER BY a.session_index""",
            (PROVIDER, ACCOUNT, external_id),
        ).fetchall()

    def observe(self, external_id: str, item: dict) -> None:
        """Compare one listed summary with the library. Call before the summary is stored."""
        with self.library.db.transaction() as c:
            live = self._live_activities(c, external_id)
            if not live:
                return  # not imported (yet), or removed from the library already
            self._clear(c, external_id, "deleted")  # Garmin still lists it
            if len(live) == 1:
                detail = sport_change(live[0]["sport"], item)
                if detail:
                    self._record(c, external_id, "sport", detail)
                else:
                    self._clear(c, external_id, "sport")
            previous = c.execute(
                """SELECT summary_json FROM provider_summaries
                WHERE provider=? AND account=? AND external_id=?""",
                (PROVIDER, ACCOUNT, external_id),
            ).fetchone()
            now = _shape(item)
            open_edit = c.execute(
                """SELECT detail_json FROM provider_changes WHERE provider=? AND account=?
                AND external_id=? AND kind='edited' AND resolved_at IS NULL""",
                (PROVIDER, ACCOUNT, external_id),
            ).fetchone()
            if open_edit:  # keep the oldest known values as "before"
                before = json.loads(open_edit["detail_json"])["before"]
            elif previous:
                before = _shape(json.loads(previous["summary_json"]))
            else:
                return
            if edit_differs(before, now):
                self._record(c, external_id, "edited", {"before": before, "after": now})
            elif open_edit:
                self._clear(c, external_id, "edited")

    def known_ids(self) -> set[str]:
        with self.library.db.connect() as c:
            return {
                r[0]
                for r in c.execute(
                    """SELECT DISTINCT s.external_id FROM sources s JOIN activities a
                    ON a.import_hash=s.import_hash WHERE s.provider=? AND s.account=?
                    AND a.deleted_at IS NULL""",
                    (PROVIDER, ACCOUNT),
                )
            }

    def evaluate_deleted(self, listed: Iterable[str]) -> dict:
        """Flag imported activities missing from a COMPLETE listing, unless it looks wrong."""
        listed = set(listed)
        known = self.known_ids()
        missing = sorted(known - listed)
        if not listed:
            log.warning("Garmin returned an empty activity list; deletions not checked")
            return {"skipped": "empty_listing", "missing": len(missing), "flagged": 0}
        if len(missing) > max(MISSING_FLOOR, MISSING_SHARE * len(known)):
            log.warning(
                "%s of %s imported activities are missing from Garmin's list; "
                "deletions not reported (likely a Garmin problem)",
                len(missing),
                len(known),
            )
            return {"skipped": "too_many_missing", "missing": len(missing), "flagged": 0}
        flagged = 0
        with self.library.db.transaction() as c:
            for external_id in sorted(known & listed):
                self._clear(c, external_id, "deleted")
            for external_id in missing:
                live = self._live_activities(c, external_id)
                start = c.execute(
                    "SELECT start FROM activities WHERE id=?", (live[0]["id"],)
                ).fetchone()[0]
                flagged += self._record(c, external_id, "deleted", {"start": start})
        return {"skipped": None, "missing": len(missing), "flagged": flagged}

    # -- reporting -----------------------------------------------------------------

    def open_changes(self) -> list[dict]:
        with self.library.db.connect() as c:
            rows = c.execute(
                """SELECT p.external_id,p.kind,p.detail_json,p.detected_at,
                a.id AS activity_id,a.name,a.start,a.sport
                FROM provider_changes p JOIN activities a ON a.id=(
                    SELECT a2.id FROM sources s JOIN activities a2 ON a2.import_hash=s.import_hash
                    WHERE s.provider=p.provider AND s.account=p.account
                    AND s.external_id=p.external_id AND a2.deleted_at IS NULL
                    ORDER BY a2.session_index LIMIT 1)
                WHERE p.provider=? AND p.account=? AND p.resolved_at IS NULL
                ORDER BY a.start DESC,p.external_id,p.kind""",
                (PROVIDER, ACCOUNT),
            ).fetchall()
        return [
            {
                "external_id": r["external_id"],
                "kind": r["kind"],
                "detail": json.loads(r["detail_json"]),
                "detected_at": r["detected_at"],
                "activity": {
                    "id": r["activity_id"],
                    "name": r["name"],
                    "start": r["start"],
                    "sport": r["sport"],
                },
            }
            for r in rows
        ]

    def open_count(self) -> int:
        return len(self.open_changes())

    # -- owner decisions -----------------------------------------------------------

    def resolve(self, external_id: str, kind: str, action: str) -> dict:
        """Apply the owner's decision. Raises KeyError (no such open change), ValueError
        (cannot be applied) or ConflictError (the activity changed meanwhile)."""
        if kind not in KINDS:
            raise ValueError("Unknown kind of change")
        if action not in ACTIONS:
            raise ValueError("Action must be accept or ignore")
        change = next(
            (
                c
                for c in self.open_changes()
                if c["external_id"] == external_id and c["kind"] == kind
            ),
            None,
        )
        if change is None:
            with self.library.db.connect() as c:
                closed = c.execute(
                    """SELECT 1 FROM provider_changes WHERE provider=? AND account=?
                    AND external_id=? AND kind=? AND resolved_at IS NOT NULL""",
                    (PROVIDER, ACCOUNT, external_id, kind),
                ).fetchone()
            if closed:
                raise ConflictError("This change is already settled")
            raise KeyError("No open change")
        result: dict = {"external_id": external_id, "kind": kind, "action": action}
        if action == "accept" and kind == "deleted":
            with self.library.db.connect() as c:
                ids = [r["id"] for r in self._live_activities(c, external_id)]
            result["removed"] = sum(self.library.delete_activity(id_) for id_ in ids)
        elif action == "accept" and kind == "sport":
            sport = change["detail"]["suggested_sport"]
            if not sport:
                raise ValueError("Skrita has no matching sport; keep it or choose one by hand")
            id_ = change["activity"]["id"]
            patch = MetadataPatch(
                expected_revision=self.library.metadata(id_)["revision"], sport=sport
            )
            self.library.update_metadata(id_, patch)  # ConflictError if it changed meanwhile
            result["sport"] = sport
        with self.library.db.transaction() as c:
            c.execute(
                """UPDATE provider_changes SET resolved_at=?,resolution=?
                WHERE provider=? AND account=? AND external_id=? AND kind=?""",
                (
                    now_iso(),
                    "accepted" if action == "accept" else "ignored",
                    PROVIDER,
                    ACCOUNT,
                    external_id,
                    kind,
                ),
            )
        return result
