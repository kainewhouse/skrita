import json
from datetime import datetime
from pathlib import Path
from uuid import NAMESPACE_URL, uuid4, uuid5
from zoneinfo import ZoneInfo

from skrita import activity_search
from skrita.analysis import ANALYSIS_VERSION, analyze, location, valid_dt
from skrita.config import Settings
from skrita.db import Database
from skrita.geo import cumulative
from skrita.jobs import enqueue, now_iso
from skrita.matching import (
    MATCH_VERSION,
    SEGMENT_TOLERANCE_M,
    match_segment,
    route_geometry,
    same_route,
)
from skrita.metadata import ConflictError, MetadataPatch, effective_activity
from skrita.models import Activity
from skrita.pace_store import PaceStore
from skrita.parsers import PARSER_VERSION, ParseError, parse
from skrita.physiology import PhysiologyStore
from skrita.power_store import PowerStore
from skrita.storage import Archive, digest
from skrita.training_store import TrainingStore


class SourceRevisionError(ValueError):
    pass


# Frozen from before the Skrita rename. Changing it would change every stable
# ID and break existing libraries and backups.
_ID_NAMESPACE = "not-strava:"


def stable_id(value: str) -> str:
    return str(uuid5(NAMESPACE_URL, _ID_NAMESPACE + value))


def same_traversal(review, start: datetime, end: datetime) -> bool:
    a, b = datetime.fromisoformat(review["start"]), datetime.fromisoformat(review["end"])
    overlap = (min(end, b) - max(start, a)).total_seconds()
    shortest = min((b - a).total_seconds(), (end - start).total_seconds())
    return shortest > 0 and overlap / shortest >= 0.8


class Library:
    def __init__(self, settings: Settings):
        self.settings = settings
        settings.initialize()
        self.db = Database(settings.db_path)
        self.db.migrate()
        self.archive = Archive(settings.data_dir)
        self.training = TrainingStore(self)
        self.training.enqueue_missing()
        self.power = PowerStore(self)
        self.power.enqueue_missing()
        self.pace = PaceStore(self)
        self.pace.enqueue_missing()
        self.physiology = PhysiologyStore(self)
        self.physiology.enqueue_missing()

    def submit(
        self,
        data: bytes,
        filename: str,
        provider: str = "file",
        account: str = "local",
        external_id: str | None = None,
    ) -> dict:
        suffix = Path(filename).suffix.lower()
        if suffix not in {".fit", ".gpx", ".tcx"}:
            raise ValueError("Supported formats: .fit, .gpx, .tcx")
        if not data or len(data) > self.settings.max_file_bytes:
            raise ValueError("File is empty or exceeds the configured size limit")
        hash_, relative = self.archive.original(data, suffix)
        external_id = external_id or hash_
        with self.db.transaction() as c:
            source = c.execute(
                "SELECT import_hash FROM sources WHERE provider=? AND account=? AND external_id=?",
                (provider, account, external_id),
            ).fetchone()
            if source and source["import_hash"] != hash_:
                raise SourceRevisionError(
                    "Source activity changed; revision reconciliation requires review"
                )
            c.execute(
                """INSERT OR IGNORE INTO imports(hash,original_path,format,byte_count,created_at)
                VALUES (?,?,?,?,?)""",
                (hash_, relative, suffix[1:], len(data), now_iso()),
            )
            c.execute(
                "INSERT OR IGNORE INTO sources VALUES (?,?,?,?,?)",
                (provider, account, external_id, hash_, now_iso()),
            )
            job = enqueue(c, "decode", f"decode:{hash_}:{PARSER_VERSION}", {"hash": hash_})
            status = c.execute("SELECT status FROM imports WHERE hash=?", (hash_,)).fetchone()[0]
        return {"import_hash": hash_, "job_id": job, "status": status}

    def submit_file(self, path: Path) -> dict:
        if path.stat().st_size > self.settings.max_file_bytes:
            raise ValueError("File exceeds the configured size limit")
        with path.open("rb") as source:
            return self.submit(source.read(self.settings.max_file_bytes + 1), path.name)

    def decode_import(self, hash_: str):
        with self.db.connect() as c:
            row = c.execute("SELECT * FROM imports WHERE hash=?", (hash_,)).fetchone()
        if row is None:
            raise ValueError("Unknown import")
        data = self.archive.resolve(row["original_path"]).read_bytes()
        if digest(data) != hash_:
            raise ParseError("Original recording checksum mismatch")
        activities = parse(data, "recording." + row["format"], self.settings.max_samples)
        stored = [(activity, *self.archive.canonical(activity)) for activity in activities]
        with self.db.transaction() as c:
            previous = c.execute(
                "SELECT * FROM activities WHERE import_hash=? ORDER BY session_index", (hash_,)
            ).fetchall()
            # Session indices are identity, not an invitation to silently transfer
            # a user's edits/reviews to a different leg after a decoder upgrade.
            if previous and {r["session_index"] for r in previous} != {
                a.session_index for a in activities
            }:
                raise ParseError(
                    "Reparse changed session layout; explicit session mapping is required"
                )
            if len(previous) > 1:
                # Each leg is identified by its recorded start. A refined end (for
                # example no longer counting the device's save delay) keeps identity.
                starts = {
                    a.session_index: a.start.isoformat() if a.start else None for a in activities
                }
                if any(starts[r["session_index"]] != r["start"] for r in previous):
                    raise ParseError(
                        "Reparse changed multi-session boundaries; explicit session mapping is required"
                    )
            run_id = str(uuid4())
            c.execute(
                "INSERT INTO decode_runs VALUES (?,?,?,?,?)",
                (run_id, hash_, PARSER_VERSION, now_iso(), len(stored)),
            )
            for activity, stream_hash, stream_path in stored:
                id_ = stable_id(f"activity:{hash_}:{activity.session_index}")
                old = next((r for r in previous if r["id"] == id_), None)
                override = c.execute(
                    "SELECT name,sport FROM activity_overrides WHERE activity_id=?", (id_,)
                ).fetchone()
                c.execute(
                    """INSERT INTO activities(id,import_hash,session_index,name,sport,start,end,
                    stream_path,stream_hash,parser_version,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)
                    ON CONFLICT(id) DO UPDATE SET stream_path=excluded.stream_path,stream_hash=excluded.stream_hash,
                    parser_version=excluded.parser_version,start=excluded.start,end=excluded.end,
                    name=excluded.name,sport=excluded.sport""",
                    (
                        id_,
                        hash_,
                        activity.session_index,
                        (override["name"] if override else None) or activity.name,
                        (override["sport"] if override else None) or activity.sport,
                        activity.start.isoformat() if activity.start else None,
                        activity.end.isoformat() if activity.end else None,
                        stream_path,
                        stream_hash,
                        activity.parser_version,
                        now_iso(),
                    ),
                )
                c.execute(
                    "INSERT INTO canonical_revisions VALUES (?,?,?,?,?)",
                    (run_id, id_, stream_hash, stream_path, activity.parser_version),
                )
                if old and old["stream_hash"] != stream_hash:
                    self._invalidate_analysis(c, id_)
                self._enqueue_analysis(c, id_, stream_hash, rerun=True)
            c.execute("UPDATE imports SET status='ready',error=NULL WHERE hash=?", (hash_,))
            if row["format"] == "fit":
                self.physiology.enqueue(c, hash_)

    def _enqueue_analysis(self, c, id_: str, stream_hash: str, rerun: bool = False):
        revision = c.execute(
            "SELECT metadata_revision FROM activities WHERE id=?", (id_,)
        ).fetchone()[0]
        job = enqueue(
            c,
            "analyze",
            f"analyze:{id_}:{stream_hash}:{ANALYSIS_VERSION}:{MATCH_VERSION}:{revision}",
            {"activity_id": id_},
            rerun,
        )
        self.training.enqueue(c, id_, rerun)
        self.power.enqueue(c, id_)
        self.pace.enqueue(c, id_)
        return job

    @staticmethod
    def _invalidate_analysis(c, id_: str):
        c.execute(
            "UPDATE activities SET analysis_json=NULL,analysis_version=NULL,analysis_input_json=NULL WHERE id=?",
            (id_,),
        )
        for table in ("best_efforts", "route_members", "segment_efforts", "activity_training"):
            c.execute(f"DELETE FROM {table} WHERE activity_id=?", (id_,))

    def reparse(self, import_hash: str | None = None) -> int:
        """Explicitly re-decode archived originals, including failed imports."""
        with self.db.transaction() as c:
            rows = c.execute(
                "SELECT hash FROM imports WHERE (? IS NULL OR hash=?) ORDER BY created_at,hash",
                (import_hash, import_hash),
            ).fetchall()
            if import_hash is not None and not rows:
                raise KeyError("Import not found")
            for row in rows:
                enqueue(
                    c,
                    "decode",
                    f"decode:{row['hash']}:{PARSER_VERSION}",
                    {"hash": row["hash"]},
                    rerun=True,
                )
        return len(rows)

    def metadata(self, id_: str) -> dict:
        row, source = self.activity(id_)
        return {
            "id": id_,
            "revision": row["edit_revision"],
            "source": {"name": source.name, "sport": source.sport},
            "overrides": {"name": row["name_override"], "sport": row["sport_override"]},
            "effective": {"name": row["name"], "sport": row["sport"]},
        }

    def update_metadata(self, id_: str, patch: MetadataPatch) -> dict:
        row, source = self.activity(id_)
        changes = patch.model_dump(exclude_unset=True, exclude={"expected_revision"})
        if not changes:
            raise ValueError("Supply at least one metadata field")
        with self.db.transaction() as c:
            fresh = c.execute("SELECT * FROM activities WHERE id=?", (id_,)).fetchone()
            edit_revision = c.execute(
                "SELECT COALESCE(MAX(revision), 0) FROM activity_edits WHERE activity_id=?", (id_,)
            ).fetchone()[0]
            if fresh["deleted_at"]:
                raise KeyError("Activity not found")
            if (
                edit_revision != patch.expected_revision
                or fresh["stream_hash"] != row["stream_hash"]
            ):
                raise ConflictError("Activity changed; reload before editing")
            old = c.execute(
                "SELECT name,sport FROM activity_overrides WHERE activity_id=?", (id_,)
            ).fetchone()
            before = dict(old) if old else {"name": None, "sport": None}
            overrides = before | changes
            if overrides == before:
                return {"id": id_, "revision": edit_revision, "changed": False}
            revision = edit_revision + 1
            sport_changed = overrides["sport"] != before["sport"]
            timestamp = now_iso()
            c.execute(
                """INSERT INTO activity_overrides VALUES (?,?,?,?) ON CONFLICT(activity_id)
                DO UPDATE SET name=excluded.name,sport=excluded.sport,updated_at=excluded.updated_at""",
                (id_, overrides["name"], overrides["sport"], timestamp),
            )
            c.execute(
                "INSERT INTO activity_edits VALUES (?,?,?,?)",
                (id_, revision, json.dumps(overrides), timestamp),
            )
            c.execute(
                "UPDATE activities SET name=?,sport=?,metadata_revision=? WHERE id=?",
                (
                    overrides["name"] or source.name,
                    overrides["sport"] or source.sport,
                    revision if sport_changed else fresh["metadata_revision"],
                    id_,
                ),
            )
            if sport_changed:
                self._invalidate_analysis(c, id_)
                job = self._enqueue_analysis(c, id_, row["stream_hash"], rerun=True)
                return {"id": id_, "revision": revision, "changed": True, "job_id": job}
        return {"id": id_, "revision": revision, "changed": True}

    def history(self, id_: str) -> dict:
        # History stays available for tombstones, without restoring them.
        self.activity(id_, include_deleted=True)
        with self.db.connect() as c:
            edits = [
                dict(r)
                for r in c.execute(
                    "SELECT revision,overrides_json,created_at FROM activity_edits WHERE activity_id=? ORDER BY revision",
                    (id_,),
                )
            ]
            streams = [
                dict(r)
                for r in c.execute(
                    """SELECT v.run_id,v.stream_hash,v.parser_version,r.completed_at
                FROM canonical_revisions v JOIN decode_runs r ON r.id=v.run_id
                WHERE v.activity_id=? ORDER BY r.completed_at,v.run_id""",
                    (id_,),
                )
            ]
        for edit in edits:
            edit["overrides"] = json.loads(edit.pop("overrides_json"))
        return {"metadata_edits": edits, "canonical_revisions": streams}

    def activity(self, id_: str, include_deleted: bool = False) -> tuple[dict, Activity]:
        with self.db.connect() as c:
            row = c.execute(
                """SELECT a.*,o.name AS name_override,o.sport AS sport_override,
                COALESCE((SELECT MAX(revision) FROM activity_edits e WHERE e.activity_id=a.id), 0) AS edit_revision
                FROM activities a LEFT JOIN activity_overrides o ON o.activity_id=a.id WHERE a.id=?""",
                (id_,),
            ).fetchone()
        if row is None or row["deleted_at"] and not include_deleted:
            raise KeyError("Activity not found")
        return dict(row), self.archive.read_activity(row["stream_path"], row["stream_hash"])

    def analyze_activity(self, id_: str):
        row, activity = self.activity(id_, include_deleted=True)
        if row["deleted_at"]:
            return
        activity = effective_activity(activity, row)
        result = analyze(activity)
        geometry = route_geometry(activity)
        with self.db.transaction() as c:
            # Recheck after computing: a deletion must not be undone by a worker.
            fresh = c.execute(
                "SELECT deleted_at,stream_hash,metadata_revision FROM activities WHERE id=?", (id_,)
            ).fetchone()
            if (
                fresh["deleted_at"]
                or fresh["stream_hash"] != row["stream_hash"]
                or fresh["metadata_revision"] != row["metadata_revision"]
            ):
                return
            c.execute(
                "UPDATE activities SET analysis_json=?,analysis_version=?,analysis_input_json=? WHERE id=?",
                (
                    result.model_dump_json(),
                    result.version,
                    json.dumps(
                        {
                            "stream_hash": row["stream_hash"],
                            "metadata_revision": row["metadata_revision"],
                            "analysis_version": ANALYSIS_VERSION,
                            "match_version": MATCH_VERSION,
                        }
                    ),
                    id_,
                ),
            )
            old_exclusions = {
                (r["kind"], r["target"]): r["excluded"]
                for r in c.execute(
                    "SELECT kind,target,excluded FROM record_reviews WHERE activity_id=?", (id_,)
                )
            }
            c.execute("DELETE FROM best_efforts WHERE activity_id=?", (id_,))
            for effort in result.efforts:
                c.execute(
                    "INSERT INTO best_efforts VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        stable_id(f"best:{id_}:{effort.kind}:{effort.target}"),
                        id_,
                        effort.kind,
                        effort.target,
                        effort.value,
                        effort.start.isoformat(),
                        effort.end.isoformat(),
                        int(effort.eligible),
                        old_exclusions.get((effort.kind, effort.target), 0),
                        effort.method,
                        result.version,
                    ),
                )
            self._assign_route(c, id_, activity, geometry)
            self._match_segments(c, id_, activity)

    def _assign_route(self, c, id_: str, activity: Activity, geometry):
        c.execute("DELETE FROM route_members WHERE activity_id=?", (id_,))
        if geometry is None:
            return
        distance = cumulative(geometry)[-1]
        candidates = c.execute(
            "SELECT * FROM routes WHERE sport=? AND distance_m BETWEEN ? AND ? ORDER BY created_at,id",
            (activity.sport, distance * 0.91, distance * 1.09),
        ).fetchall()
        route_id = next(
            (r["id"] for r in candidates if same_route(json.loads(r["geometry_json"]), geometry)),
            None,
        )
        if route_id is None:
            geometry_hash = digest(json.dumps(geometry).encode())
            route_id = stable_id(f"route:{id_}:{activity.sport}:{geometry_hash}:{MATCH_VERSION}")
            c.execute(
                "INSERT OR IGNORE INTO routes VALUES (?,?,?,?,?,?,?,?)",
                (
                    route_id,
                    activity.sport,
                    activity.name,
                    id_,
                    json.dumps(geometry),
                    distance,
                    MATCH_VERSION,
                    now_iso(),
                ),
            )
        c.execute("INSERT INTO route_members VALUES (?,?,?)", (id_, route_id, MATCH_VERSION))

    def _match_segments(self, c, id_: str, activity: Activity):
        # Remove current derived matches even if the new track has no candidates.
        # Reviews live independently and survive absent or shifted derived efforts.
        c.execute(
            """DELETE FROM segment_efforts WHERE activity_id=? AND segment_version_id IN (
            SELECT v.id FROM segment_versions v JOIN segments s ON s.id=v.segment_id
            WHERE v.version=s.current_version)""",
            (id_,),
        )
        reviews = c.execute(
            "SELECT * FROM segment_reviews WHERE activity_id=? AND excluded=1", (id_,)
        ).fetchall()
        points = [location(p) for p in activity.samples if location(p)]
        if not points:
            return
        lat, lon = [p[0] for p in points], [p[1] for p in points]
        # Broad index shortlist (one degree pad is safe even at high latitudes).
        # Full path alignment below determines acceptance, not this bounding box.
        segments = c.execute(
            """SELECT v.* FROM segment_versions v JOIN segments s ON s.id=v.segment_id
            JOIN segment_bounds b ON b.id=v.id WHERE s.sport=? AND v.version=s.current_version
            AND b.max_lat>=? AND b.min_lat<=? AND b.max_lon>=? AND b.min_lon<=?""",
            (activity.sport, min(lat) - 1, max(lat) + 1, min(lon) - 1, max(lon) + 1),
        ).fetchall()
        for segment in segments:
            matches = match_segment(
                activity, json.loads(segment["geometry_json"]), segment["tolerance_m"]
            )
            for match in matches:
                start = match.start.isoformat()
                c.execute(
                    "INSERT INTO segment_efforts VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        stable_id(f"segment:{segment['id']}:{id_}:{start}"),
                        segment["id"],
                        id_,
                        start,
                        match.end.isoformat(),
                        match.elapsed_s,
                        match.distance_m,
                        match.uncertainty_s,
                        int(match.eligible),
                        int(
                            any(
                                r["segment_version_id"] == segment["id"]
                                and same_traversal(r, match.start, match.end)
                                for r in reviews
                            )
                        ),
                        json.dumps(match.diagnostics),
                        MATCH_VERSION,
                    ),
                )

    def create_segment(
        self,
        activity_id: str,
        start_index: int,
        end_index: int,
        name: str,
        segment_id: str | None = None,
        expected_stream_hash: str | None = None,
        expected_sport: str | None = None,
    ) -> dict:
        row, activity = self.activity(activity_id)
        activity = effective_activity(activity, row)
        if (expected_stream_hash is not None and row["stream_hash"] != expected_stream_hash) or (
            expected_sport is not None and activity.sport != expected_sport
        ):
            raise ConflictError("Activity changed; reload before creating a segment")
        if not name.strip() or len(name) > 200:
            raise ValueError("Segment name must contain 1–200 characters")
        if not 0 <= start_index < end_index < len(activity.samples):
            raise ValueError("Choose ordered, in-range sample indices")
        selected = activity.samples[start_index : end_index + 1]
        points = [location(p) for p in selected]
        if any(p is None for p in points) or len({p.part for p in selected}) > 1:
            raise ValueError("Segment must have continuous GPS geometry")
        if any(p.time is not None for p in selected) and any(
            valid_dt(a, b) is None for a, b in zip(selected, selected[1:], strict=False)
        ):
            raise ValueError(
                "A timed segment definition cannot bridge missing time or recording gaps"
            )
        distance = cumulative(points)[-1]
        if distance < 50:
            raise ValueError("Initial segment matcher requires at least 50 metres")
        id_ = segment_id or str(uuid4())
        with self.db.transaction() as c:
            fresh = c.execute("SELECT * FROM activities WHERE id=?", (activity_id,)).fetchone()
            if (
                fresh["deleted_at"]
                or fresh["stream_hash"] != row["stream_hash"]
                or fresh["metadata_revision"] != row["metadata_revision"]
            ):
                raise ConflictError("Activity changed; reload before creating a segment")
            version = 1
            if segment_id:
                old = c.execute("SELECT * FROM segments WHERE id=?", (segment_id,)).fetchone()
                if old is None:
                    raise KeyError("Segment not found")
                if old["sport"] != activity.sport:
                    raise ValueError("A segment revision cannot change sport")
                version = old["current_version"] + 1
                c.execute(
                    "UPDATE segments SET name=?,current_version=? WHERE id=?",
                    (name.strip(), version, id_),
                )
            else:
                c.execute(
                    "INSERT INTO segments VALUES (?,?,?,?,?)",
                    (id_, name.strip(), activity.sport, version, now_iso()),
                )
            cursor = c.execute(
                """INSERT INTO segment_versions(segment_id,version,reference_activity_id,geometry_json,distance_m,tolerance_m,created_at)
                VALUES (?,?,?,?,?,?,?)""",
                (
                    id_,
                    version,
                    activity_id,
                    json.dumps(points),
                    distance,
                    SEGMENT_TOLERANCE_M,
                    now_iso(),
                ),
            )
            lat, lon = [p[0] for p in points], [p[1] for p in points]
            c.execute(
                "INSERT INTO segment_bounds VALUES (?,?,?,?,?)",
                (cursor.lastrowid, min(lat), max(lat), min(lon), max(lon)),
            )
            for activity_row in c.execute(
                "SELECT id,stream_hash FROM activities WHERE sport=? AND deleted_at IS NULL",
                (activity.sport,),
            ).fetchall():
                self._enqueue_analysis(
                    c, activity_row["id"], activity_row["stream_hash"], rerun=True
                )
        return {"id": id_, "version": version, "distance_m": distance}

    def rebuild(self) -> int:
        with self.db.transaction() as c:
            rows = c.execute(
                "SELECT id,stream_hash FROM activities WHERE deleted_at IS NULL"
            ).fetchall()
            for row in rows:
                self._enqueue_analysis(c, row["id"], row["stream_hash"], rerun=True)
                self.power.enqueue(c, row["id"], force=True)
                self.pace.enqueue(c, row["id"], force=True)
        return len(rows)

    def delete_activity(self, id_: str) -> bool:
        with self.db.transaction() as c:
            cursor = c.execute(
                "UPDATE activities SET deleted_at=? WHERE id=? AND deleted_at IS NULL",
                (now_iso(), id_),
            )
            return cursor.rowcount == 1

    def set_excluded(self, kind: str, id_: str, excluded: bool) -> bool:
        tables = {"record": "best_efforts", "segment": "segment_efforts"}
        if kind not in tables:
            raise ValueError("Unknown effort kind")
        with self.db.transaction() as c:
            effort = c.execute(f"SELECT * FROM {tables[kind]} WHERE id=?", (id_,)).fetchone()
            if effort is None:
                return False
            if kind == "record":
                c.execute(
                    """INSERT INTO record_reviews VALUES (?,?,?,?,?) ON CONFLICT(activity_id,kind,target)
                    DO UPDATE SET excluded=excluded.excluded,updated_at=excluded.updated_at""",
                    (
                        effort["activity_id"],
                        effort["kind"],
                        effort["target"],
                        int(excluded),
                        now_iso(),
                    ),
                )
            else:
                reviews = c.execute(
                    "SELECT * FROM segment_reviews WHERE activity_id=? AND segment_version_id=?",
                    (effort["activity_id"], effort["segment_version_id"]),
                ).fetchall()
                for review in reviews:
                    if same_traversal(
                        review,
                        datetime.fromisoformat(effort["start"]),
                        datetime.fromisoformat(effort["end"]),
                    ):
                        c.execute(
                            "UPDATE segment_reviews SET excluded=?,updated_at=? WHERE id=?",
                            (int(excluded), now_iso(), review["id"]),
                        )
                c.execute(
                    """INSERT INTO segment_reviews VALUES (?,?,?,?,?,?,?) ON CONFLICT(id)
                    DO UPDATE SET excluded=excluded.excluded,updated_at=excluded.updated_at""",
                    (
                        id_,
                        effort["activity_id"],
                        effort["segment_version_id"],
                        effort["start"],
                        effort["end"],
                        int(excluded),
                        now_iso(),
                    ),
                )
            cursor = c.execute(
                f"UPDATE {tables[kind]} SET excluded=? WHERE id=?", (int(excluded), id_)
            )
            return cursor.rowcount == 1

    def restore_activity(self, id_: str) -> bool:
        with self.db.transaction() as c:
            row = c.execute(
                "SELECT * FROM activities WHERE id=? AND deleted_at IS NOT NULL", (id_,)
            ).fetchone()
            if row is None:
                return False
            c.execute("UPDATE activities SET deleted_at=NULL WHERE id=?", (id_,))
            self._enqueue_analysis(c, id_, row["stream_hash"], rerun=True)
            return True

    def list_activities(
        self, limit: int = 100, offset: int = 0, sport: str | None = None
    ) -> list[dict]:
        with self.db.connect() as c:
            return activity_search.list_page(c, limit, offset, sport)

    def search_activities(
        self, filters: activity_search.SearchFilters, limit: int = 50, cursor: str | None = None
    ) -> dict:
        with self.db.connect() as c:
            return activity_search.search(c, filters, limit, cursor)

    def records(self, sport: str | None = None) -> list[dict]:
        with self.db.connect() as c:
            rows = c.execute(
                """SELECT * FROM (SELECT e.*,a.sport,a.name,
                ROW_NUMBER() OVER (PARTITION BY a.sport,e.kind,e.target ORDER BY
                    CASE WHEN e.kind='power' THEN -e.value ELSE e.value END,e.start,e.id) AS rank
                FROM best_efforts e JOIN activities a ON a.id=e.activity_id
                WHERE a.deleted_at IS NULL AND e.eligible=1 AND e.excluded=0 AND (? IS NULL OR a.sport=?))
                WHERE rank=1 ORDER BY sport,kind,target""",
                (sport, sport),
            ).fetchall()
        return [dict(row) for row in rows]

    def summary(self, timezone: str = "UTC", sport: str | None = None) -> dict:
        zone = ZoneInfo(timezone)
        with self.db.connect() as c:
            rows = c.execute(
                "SELECT start,analysis_json FROM activities WHERE deleted_at IS NULL AND (? IS NULL OR sport=?)",
                (sport, sport),
            ).fetchall()
        periods = {}
        pending, unknown_date = 0, 0
        for row in rows:
            if not row["analysis_json"]:
                pending += 1
                continue
            if not row["start"]:
                unknown_date += 1
                continue
            date = datetime.fromisoformat(row["start"]).astimezone(zone).date().isoformat()
            group = periods.setdefault(
                date,
                {
                    "date": date,
                    "count": 0,
                    "distance_m": 0.0,
                    "distance_known": 0,
                    "elapsed_s": 0.0,
                    "elapsed_known": 0,
                },
            )
            group["count"] += 1
            metrics = json.loads(row["analysis_json"])["metrics"]
            for metric, known in (("distance_m", "distance_known"), ("elapsed_s", "elapsed_known")):
                value = metrics[metric]["value"]
                if value is not None:
                    group[metric] += value
                    group[known] += 1
        return {
            "timezone": timezone,
            "activity_count": len(rows),
            "pending_count": pending,
            "unknown_date_count": unknown_date,
            "days": sorted(periods.values(), key=lambda p: p["date"]),
        }
