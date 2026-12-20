"""Personal segment history, independent from the persisted ranking and discovery stores."""

import json

from skrita.discovery import valid_suggestions
from skrita.geo import resample
from skrita.metadata import effective_activity
from skrita.segment_profile import segment_profile


def _snapshot(c, root):
    rows = {
        row["id"]: row
        for row in c.execute(
            "SELECT id,stream_hash,sport,name FROM activities WHERE deleted_at IS NULL"
        )
    }
    return rows, valid_suggestions(root, rows)


def _rank(efforts):
    efforts.sort(key=lambda e: (e["elapsed_s"], e["start"], e["id"]))
    rank = 0
    for e in efforts:
        e["eligible"], e["excluded"] = bool(e["eligible"]), bool(e["excluded"])
        if e["eligible"] and not e["excluded"]:
            rank += 1
            e["rank"] = rank
        else:
            e["rank"] = None
    return efforts


def _name(item):
    return "Repeated " + item["kind"]


def _suggested_history(item, rows):
    return _rank(
        [
            t
            | {"activity_name": rows[t["activity_id"]]["name"], "eligible": True, "excluded": False}
            for t in item["traversals"]
        ]
    )


def suggested_hits(c, root, activity_id, saved, limit):
    """Keep scan times separate from reviewed, saved definitions and their ranks."""
    rows, report = _snapshot(c, root)
    hits = []
    saved_boundaries = {(e["start"], e["end"]) for e in saved}
    for item in report["suggestions"]:
        if activity_id not in item["activity_ids"]:
            continue
        efforts = _suggested_history(item, rows)
        for effort in efforts:
            if effort["activity_id"] != activity_id:
                continue
            if (effort["start"], effort["end"]) in saved_boundaries:
                continue
            hits.append(
                dict(
                    id=effort["id"],
                    segment_id=item["id"],
                    segment_name=_name(item),
                    start=effort["start"],
                    elapsed_s=effort["elapsed_s"],
                    distance_m=effort["distance_m"],
                    rank=effort["rank"],
                    ranked_count=len(efforts),
                    rise_m=item["rise_m"],
                )
            )
    hits.sort(key=lambda hit: (hit["start"], hit["id"]))
    return dict(
        suggested_segments=hits[:limit],
        suggested_segment_total=len(hits),
        suggestions_stale=report["stale"],
    )


def _history(c, root, segment_id, suggested):
    if suggested:
        rows, report = _snapshot(c, root)
        for item in report["suggestions"]:
            if item["id"] == segment_id:
                return dict(
                    id=segment_id,
                    name=_name(item),
                    sport=item["sport"],
                    distance_m=item["distance_m"],
                    points=item["points"],
                    efforts=_suggested_history(item, rows),
                )
        raise KeyError("Suggestion not found")
    definition = c.execute(
        """SELECT s.name,s.sport,v.id,v.geometry_json,v.distance_m
        FROM segments s JOIN segment_versions v ON v.segment_id=s.id
        WHERE s.id=? AND v.version=s.current_version""",
        (segment_id,),
    ).fetchone()
    if definition is None:
        raise KeyError("Segment not found")
    efforts = [
        dict(r)
        for r in c.execute(
            """SELECT e.id,e.activity_id,a.name AS activity_name,e.start,e.end,e.elapsed_s,
               e.distance_m,e.uncertainty_s,e.eligible,e.excluded FROM segment_efforts e
               JOIN activities a ON a.id=e.activity_id
               WHERE e.segment_version_id=? AND a.deleted_at IS NULL""",
            (definition["id"],),
        )
    ]
    return dict(
        id=segment_id,
        name=definition["name"],
        sport=definition["sport"],
        distance_m=definition["distance_m"],
        points=[
            dict(latitude=lat, longitude=lon)
            for lat, lon in resample(json.loads(definition["geometry_json"]), 10, 400)
        ],
        efforts=_rank(efforts),
    )


def segment_results(library, segment_id, suggested=False, effort_id=None):
    with library.db.connect() as c:
        c.execute("BEGIN")
        history = _history(c, library.settings.data_dir, segment_id, suggested)
        if effort_id is None:
            return history
        effort = next((e for e in history["efforts"] if e["id"] == effort_id), None)
        if effort is None:
            raise KeyError("Effort not found for this segment")
        row = c.execute(
            "SELECT sport,stream_path,stream_hash FROM activities WHERE id=? AND deleted_at IS NULL",
            (effort["activity_id"],),
        ).fetchone()
    # Read exactly the immutable stream from the same snapshot as the chosen effort.
    activity = library.archive.read_activity(row["stream_path"], row["stream_hash"])
    return segment_profile(effective_activity(activity, row), effort)
