"""Read-only, bounded activity cards from one SQLite snapshot.

This query deliberately uses stored derivations only: it does not open canonical
streams, recalculate efforts, or maintain a second personal-record cache.
"""

import json
import sqlite3

from skrita.db import Database
from skrita.segment_results import suggested_hits


def activity_context(db: Database, activity_id: str, limit: int = 50) -> dict:
    if not 1 <= limit <= 200:
        raise ValueError("Context limit must be between 1 and 200")
    with db.connect() as c:
        # connect() is autocommit; BEGIN pins all reads to the same WAL snapshot
        # without taking the write lock used by processing jobs.
        c.execute("BEGIN")
        try:
            activity = c.execute(
                "SELECT sport FROM activities WHERE id=? AND deleted_at IS NULL",
                (activity_id,),
            ).fetchone()
            if activity is None:
                raise KeyError("Activity not found")
            best, best_total = _best_efforts(c, activity_id, activity["sport"], limit)
            segments, segment_total = _segment_efforts(c, activity_id, limit)
            return {
                "activity_id": activity_id,
                "best_efforts": best,
                "best_effort_total": best_total,
                "segment_efforts": segments,
                "segment_effort_total": segment_total,
                **suggested_hits(c, db.path.parent, activity_id, segments, limit),
                "route": _route(c, activity_id),
            }
        finally:
            c.rollback()


def _best_efforts(
    c: sqlite3.Connection, activity_id: str, sport: str, limit: int
) -> tuple[list[dict], int]:
    total = c.execute(
        "SELECT count(*) FROM best_efforts WHERE activity_id=?", (activity_id,)
    ).fetchone()[0]
    rows = c.execute(
        """WITH target AS (
            SELECT * FROM best_efforts WHERE activity_id=? ORDER BY kind,target,id LIMIT ?
        ), pool AS (
            SELECT e.id,e.kind,e.target,
                ROW_NUMBER() OVER (PARTITION BY e.kind,e.target ORDER BY
                    CASE WHEN e.kind='power' THEN -e.value ELSE e.value END,e.start,e.id) AS rank
            FROM best_efforts e JOIN activities a ON a.id=e.activity_id
            WHERE a.deleted_at IS NULL AND a.sport=? AND e.eligible=1 AND e.excluded=0
                AND EXISTS (SELECT 1 FROM target t WHERE t.kind=e.kind AND t.target=e.target)
        ), sizes AS (
            SELECT kind,target,count(*) AS ranked_count FROM pool GROUP BY kind,target
        )
        SELECT t.id,t.kind,t.target,t.value,t.start,t.end,t.eligible,t.excluded,
            t.method,t.analysis_version,p.rank,coalesce(s.ranked_count,0) AS ranked_count
        FROM target t LEFT JOIN pool p ON p.id=t.id
        LEFT JOIN sizes s ON s.kind=t.kind AND s.target=t.target
        ORDER BY t.kind,t.target,t.id""",
        (activity_id, limit, sport),
    ).fetchall()
    return [dict(row) for row in rows], total


def _segment_efforts(c: sqlite3.Connection, activity_id: str, limit: int) -> tuple[list[dict], int]:
    total = c.execute(
        """SELECT count(*) FROM segment_efforts e
        JOIN segment_versions v ON v.id=e.segment_version_id
        JOIN segments s ON s.id=v.segment_id
        WHERE e.activity_id=? AND v.version=s.current_version""",
        (activity_id,),
    ).fetchone()[0]
    rows = c.execute(
        """WITH target AS (
            SELECT e.*,s.id AS segment_id,s.name AS segment_name,v.version AS segment_version
            FROM segment_efforts e JOIN segment_versions v ON v.id=e.segment_version_id
            JOIN segments s ON s.id=v.segment_id
            WHERE e.activity_id=? AND v.version=s.current_version
            ORDER BY e.start,e.id LIMIT ?
        ), pool AS (
            SELECT e.id,e.segment_version_id,
                ROW_NUMBER() OVER (PARTITION BY e.segment_version_id
                    ORDER BY e.elapsed_s,e.start,e.id) AS rank
            FROM segment_efforts e JOIN activities a ON a.id=e.activity_id
            WHERE a.deleted_at IS NULL AND e.eligible=1 AND e.excluded=0
                AND e.segment_version_id IN (SELECT segment_version_id FROM target)
        ), sizes AS (
            SELECT segment_version_id,count(*) AS ranked_count FROM pool GROUP BY segment_version_id
        )
        SELECT t.id,t.segment_id,t.segment_name,t.segment_version,t.elapsed_s,t.distance_m,
            t.start,t.end,t.uncertainty_s,t.eligible,t.excluded,p.rank,
            coalesce(s.ranked_count,0) AS ranked_count
        FROM target t LEFT JOIN pool p ON p.id=t.id
        LEFT JOIN sizes s ON s.segment_version_id=t.segment_version_id
        ORDER BY t.start,t.id""",
        (activity_id, limit),
    ).fetchall()
    return [dict(row) for row in rows], total


def _route(c: sqlite3.Connection, activity_id: str) -> dict | None:
    row = c.execute(
        """SELECT r.id,r.name,r.method_version FROM routes r
        JOIN route_members m ON m.route_id=r.id WHERE m.activity_id=?""",
        (activity_id,),
    ).fetchone()
    if row is None:
        return None
    route = dict(row)
    route["activity_count"] = c.execute(
        """SELECT count(*) FROM route_members m JOIN activities a ON a.id=m.activity_id
        WHERE m.route_id=? AND a.deleted_at IS NULL""",
        (route["id"],),
    ).fetchone()[0]
    rows = c.execute(
        """SELECT a.id,a.name,a.sport,a.start,a.end,a.analysis_json
        FROM route_members m JOIN activities a ON a.id=m.activity_id
        WHERE m.route_id=? AND a.deleted_at IS NULL ORDER BY a.start DESC,a.id LIMIT 10""",
        (route["id"],),
    ).fetchall()
    activities = []
    for row in rows:
        activity = dict(row)
        analysis = json.loads(activity.pop("analysis_json") or "null")
        activity["analysis"] = (
            {key: analysis[key] for key in ("version", "metrics", "warnings")}
            if analysis is not None
            else None
        )
        activities.append(activity)
    route["activities"] = activities
    route["truncated"] = route["activity_count"] > len(activities)
    return route
