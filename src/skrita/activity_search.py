"""Activity list queries: filters, keyset pagination and current-library PR counts.

Reads stored activity, photo, provider and effort rows only; no canonical stream is
opened. The PR count reuses the personal-records ordering (see docs/ALGORITHMS.md
§ Current-library PR count and docs/ARCHITECTURE.md § Activity search).
"""

import base64
import binascii
import json
import sqlite3
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from skrita.garmin_context import PROFILES

# Build once from the application allowlist, never user input. Joining by the
# indexed activity import avoids rescanning all source rows for every card.
_PROFILE_ROWS = ",".join(
    f"('{sport}','{key}','{label}')" for (sport, key), label in PROFILES.items()
)
_PROFILES = f"""WITH types(sport,kind,label) AS (VALUES {_PROFILE_ROWS}),
labels AS MATERIALIZED (
    SELECT a.id,t.label AS display_sport FROM sources s
    JOIN provider_summaries ps USING(provider,account,external_id)
    JOIN activities a ON a.import_hash=s.import_hash AND a.deleted_at IS NULL
    JOIN types t ON t.sport=a.sport AND t.kind=CASE WHEN json_valid(ps.summary_json)
        THEN CASE WHEN NOT coalesce(json_extract(ps.summary_json,'$.isParent'),0)
            THEN json_extract(ps.summary_json,'$.activityType.typeKey') END END
    WHERE s.provider='garmin'
    AND NOT EXISTS(SELECT 1 FROM activities other WHERE other.import_hash=a.import_hash AND other.id!=a.id)
    GROUP BY a.id HAVING count(DISTINCT t.label)=1
) """
MAX_QUERY_LENGTH = 200
MAX_TERMS = 8
ORDER = "start_desc_id_asc"
CURSOR_PREFIX = "v1."

_SUMMARY_COLUMNS = (
    "a.id,a.name,a.sport,a.start,a.end,a.analysis_json,a.analysis_version,l.display_sport,"
    "i.format AS source_format,o.name IS NOT NULL AS name_overridden"
)
_ACTIVITY_ROWS = """activities a LEFT JOIN labels l ON a.id=l.id
    JOIN imports i ON i.hash=a.import_hash
    LEFT JOIN activity_overrides o ON o.activity_id=a.id"""

# Current rank-1 efforts with the exact /api/records ordering: the page's eligible
# efforts that equal their sport/kind/target best value and have no earlier tie.
# One aggregate pass over the page's sports is O(efforts) with a small constant;
# NOT INDEXED keeps SQLite from walking the ranking index with random row lookups,
# which measured slower. A per-effort "anything better?" probe was faster on
# average but degrades badly when another sport dominates a target (cycling 1 km
# efforts are all faster than running ones). See docs/VALIDATION.md.
_PAGE_WITH_PRS = (
    _PROFILES
    + """, page AS ({page}),
mine AS (
    SELECT e.id,e.activity_id,e.kind,e.target,e.value,e.start,p.sport
    FROM best_efforts e JOIN page p ON p.id=e.activity_id
    WHERE e.eligible=1 AND e.excluded=0
), best AS (
    SELECT a.sport,e.kind,e.target,
        MIN(CASE WHEN e.kind='power' THEN -e.value ELSE e.value END) AS ranked
    FROM best_efforts e NOT INDEXED JOIN activities a ON a.id=e.activity_id
    WHERE a.deleted_at IS NULL AND e.eligible=1 AND e.excluded=0
        AND a.sport IN (SELECT sport FROM page)
    GROUP BY a.sport,e.kind,e.target
), prs AS (
    SELECT m.activity_id,count(*) AS pr_count FROM mine m
    JOIN best b ON b.sport=m.sport AND b.kind=m.kind AND b.target=m.target
        AND b.ranked=(CASE WHEN m.kind='power' THEN -m.value ELSE m.value END)
    WHERE NOT EXISTS (
        SELECT 1 FROM best_efforts o JOIN activities oa ON oa.id=o.activity_id
        WHERE o.kind=m.kind AND o.target=m.target AND o.eligible=1 AND o.value=m.value
            AND o.excluded=0 AND oa.sport=m.sport AND oa.deleted_at IS NULL
            AND (o.start<m.start OR (o.start=m.start AND o.id<m.id))
    )
    GROUP BY m.activity_id
)
SELECT page.*,coalesce(prs.pr_count,0) AS pr_count,
    (SELECT count(*) FROM activity_photos ph WHERE ph.activity_id=page.id) AS photo_count,
    (SELECT ph.id FROM activity_photos ph WHERE ph.activity_id=page.id
        ORDER BY ph.position,ph.id LIMIT 1) AS cover_photo_id
FROM page
LEFT JOIN prs ON prs.activity_id=page.id
ORDER BY page.start DESC,page.id"""
)


@dataclass(frozen=True)
class SearchFilters:
    q: str | None = None
    sport: str | None = None
    start_from: date | None = None
    start_to: date | None = None
    timezone: str = "UTC"


def automatic_title(source_format: str, sport: str) -> str | None:
    # The FIT decoder generates a placeholder from the raw sport. GPX and TCX
    # names can be authored, even if they happen to look like that placeholder.
    return sport.replace("_", " ").title() if source_format == "fit" else None


def _summary(row: sqlite3.Row) -> dict:
    item = dict(row)
    item["automatic_title"] = automatic_title(
        item.pop("source_format"), item["display_sport"] or item["sport"]
    )
    item["name_overridden"] = bool(item["name_overridden"])
    item["analysis"] = json.loads(item.pop("analysis_json") or "null")
    if item["analysis"] is not None:
        item["analysis"].pop("splits", None)
    return item


def _escape_like(term: str) -> str:
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _filter_sql(filters: SearchFilters) -> tuple[list[str], list]:
    clauses, params = ["a.deleted_at IS NULL"], []
    if filters.q is not None:
        if len(filters.q) > MAX_QUERY_LENGTH:
            raise ValueError(f"Search text is limited to {MAX_QUERY_LENGTH} characters")
        terms = filters.q.split()
        if len(terms) > MAX_TERMS:
            raise ValueError(f"Search is limited to {MAX_TERMS} words")
        for term in terms:
            clauses.append(
                """(CASE WHEN i.format='fit' AND o.name IS NULL
                    THEN replace(coalesce(l.display_sport,a.sport),'_',' ')
                    ELSE a.name END) LIKE ? ESCAPE '\\'"""
            )
            params.append(f"%{_escape_like(term)}%")
    if filters.sport:
        clauses.append("(a.sport=? OR l.display_sport=?)")
        params.extend((filters.sport, filters.sport))
    if filters.start_from or filters.start_to:
        try:
            zone = ZoneInfo(filters.timezone)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError("Unknown timezone") from None
        if filters.start_from and filters.start_to and filters.start_from > filters.start_to:
            raise ValueError("start_from must not be later than start_to")
        clauses.append("a.start IS NOT NULL")
        # Stored starts are UTC isoformat strings, so string order is time order.
        if filters.start_from:
            clauses.append("a.start>=?")
            params.append(_utc_bound(filters.start_from, zone))
        if filters.start_to:
            clauses.append("a.start<?")
            params.append(_utc_bound(filters.start_to + timedelta(days=1), zone))
    return clauses, params


def _utc_bound(day: date, zone: ZoneInfo) -> str:
    return datetime.combine(day, time(), zone).astimezone(UTC).isoformat()


def encode_cursor(start: str | None, id_: str) -> str:
    raw = json.dumps([start, id_], separators=(",", ":")).encode()
    return CURSOR_PREFIX + base64.urlsafe_b64encode(raw).decode().rstrip("=")


def decode_cursor(cursor: str) -> tuple[str | None, str]:
    try:
        if not cursor.startswith(CURSOR_PREFIX) or len(cursor) > 512:
            raise ValueError
        payload = cursor[len(CURSOR_PREFIX) :]
        value = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        start, id_ = value
        if not isinstance(id_, str) or not (start is None or isinstance(start, str)):
            raise ValueError
        return start, id_
    except (ValueError, TypeError, binascii.Error, UnicodeDecodeError):
        raise ValueError("Invalid cursor") from None


def _cursor_sql(cursor: str) -> tuple[str, list]:
    start, id_ = decode_cursor(cursor)
    if start is None:
        return "(a.start IS NULL AND a.id>?)", [id_]
    return (
        "(a.start<? OR (a.start=? AND a.id>?) OR a.start IS NULL)",
        [start, start, id_],
    )


def _page(c: sqlite3.Connection, where: list[str], params: list, limit: int, offset: int = 0):
    page = (
        f"SELECT {_SUMMARY_COLUMNS} FROM {_ACTIVITY_ROWS} WHERE {' AND '.join(where)} "
        # SQLite sorts NULL lowest, so unknown starts come last under DESC.
        "ORDER BY a.start DESC,a.id LIMIT ? OFFSET ?"
    )
    return c.execute(_PAGE_WITH_PRS.format(page=page), (*params, limit, offset)).fetchall()


def list_page(
    c: sqlite3.Connection, limit: int, offset: int = 0, sport: str | None = None
) -> list[dict]:
    """The legacy plain-list contract: offset pagination with an optional sport."""
    where, params = _filter_sql(SearchFilters(sport=sport))
    return [_summary(row) for row in _page(c, where, params, limit, offset)]


def search(
    c: sqlite3.Connection, filters: SearchFilters, limit: int = 50, cursor: str | None = None
) -> dict:
    if not 1 <= limit <= 200:
        raise ValueError("Search limit must be between 1 and 200")
    where, params = _filter_sql(filters)
    page_where, page_params = list(where), list(params)
    if cursor:
        clause, values = _cursor_sql(cursor)
        page_where.append(clause)
        page_params += values
    # connect() is autocommit; BEGIN pins page, total and counts to one snapshot.
    c.execute("BEGIN")
    try:
        rows = _page(c, page_where, page_params, limit + 1)
        total = c.execute(
            _PROFILES + f"SELECT count(*) FROM {_ACTIVITY_ROWS} WHERE {' AND '.join(where)}",
            params,
        ).fetchone()[0]
        sports = [
            dict(row)
            for row in c.execute(
                _PROFILES
                + """SELECT sport,count(*) AS count FROM (
                    SELECT sport FROM activities WHERE deleted_at IS NULL
                    UNION ALL SELECT display_sport FROM labels
                ) GROUP BY sport ORDER BY count DESC,sport"""
            )
        ]
    finally:
        c.rollback()
    items = [_summary(row) for row in rows[:limit]]
    more = len(rows) > limit
    return {
        "items": items,
        "total": total,
        "next_cursor": encode_cursor(items[-1]["start"], items[-1]["id"]) if more else None,
        "limit": limit,
        "order": ORDER,
        "pr_count_basis": "current_library",
        "sports": sports,
    }
