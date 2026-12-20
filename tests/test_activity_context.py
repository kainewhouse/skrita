import importlib
import json
from datetime import datetime, timedelta

import pytest
from conftest import gpx_bytes
from fastapi.testclient import TestClient

from skrita.activity_context import activity_context
from skrita.api import create_app
from skrita.config import Settings
from skrita.metadata import MetadataPatch
from skrita.worker import Worker

STAMP = "2026-01-01T12:00:00+00:00"
LATER = "2026-01-02T12:00:00+00:00"


def add_activity(c, id_, *, sport="cycling", start=STAMP, deleted=False, analysis=None):
    # No archives exist: context must be answerable entirely from stored rows.
    c.execute(
        "INSERT INTO imports(hash,original_path,format,byte_count,created_at) VALUES (?,?,?,?,?)",
        (id_, "missing-original", "gpx", 1, STAMP),
    )
    c.execute(
        """INSERT INTO activities(id,import_hash,session_index,name,sport,start,end,
        stream_path,stream_hash,parser_version,created_at,deleted_at,analysis_json)
        VALUES (?,?,0,?,?,?,?,?,?,?,?,?,?)""",
        (
            id_,
            id_,
            "Synthetic " + id_,
            sport,
            start,
            LATER,
            "missing-stream",
            "test-hash",
            "test",
            STAMP,
            STAMP if deleted else None,
            json.dumps(analysis) if analysis is not None else None,
        ),
    )


def add_best(c, id_, activity="subject", *, kind="distance", target=1000, value=100, **flags):
    c.execute(
        "INSERT INTO best_efforts VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (
            id_,
            activity,
            kind,
            target,
            value,
            flags.get("start", STAMP),
            LATER,
            flags.get("eligible", 1),
            flags.get("excluded", 0),
            "synthetic",
            "test-analysis",
        ),
    )


def add_segment(c, name="segment", *, current=1):
    c.execute("INSERT INTO segments VALUES (?,?,?,?,?)", (name, name, "cycling", current, STAMP))
    versions = []
    for version in range(1, current + 1):
        result = c.execute(
            """INSERT INTO segment_versions(segment_id,version,reference_activity_id,
            geometry_json,distance_m,tolerance_m,created_at) VALUES (?,?,?,?,?,?,?)""",
            (name, version, "subject", "[]", 500, 15, STAMP),
        )
        versions.append(result.lastrowid)
    return versions


def add_segment_effort(c, id_, version, activity="subject", *, elapsed=100, **flags):
    c.execute(
        "INSERT INTO segment_efforts VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            id_,
            version,
            activity,
            flags.get("start", STAMP),
            LATER,
            elapsed,
            500,
            2,
            flags.get("eligible", 1),
            flags.get("excluded", 0),
            "{}",
            "test-match",
        ),
    )


@pytest.fixture
def seeded(library):
    with library.db.transaction() as c:
        add_activity(c, "subject")
        add_activity(c, "peer")
        add_activity(c, "deleted", deleted=True)
        add_activity(c, "running", sport="running")
    return library


def test_best_rankings_use_active_sport_pool_and_records_tie_order(seeded):
    with seeded.db.transaction() as c:
        add_best(c, "z-distance", start=LATER)
        add_best(c, "a-distance", "peer")
        add_best(c, "dead-distance", "deleted", value=1)
        add_best(c, "run-distance", "running", value=1)
        add_best(c, "a-power", kind="power", target=5, value=300)
        add_best(c, "z-power", "peer", kind="power", target=5, value=300)
    result = activity_context(seeded.db, "subject")
    distance, power = result["best_efforts"]
    assert (distance["rank"], distance["ranked_count"]) == (2, 2)
    assert (power["rank"], power["ranked_count"]) == (1, 2)
    assert power["method"] == "synthetic"
    assert power["analysis_version"] == "test-analysis"
    assert power["eligible"] == 1 and power["excluded"] == 0
    assert result["best_effort_total"] == 2
    assert {r["id"] for r in seeded.records()} == {"a-distance", "a-power", "run-distance"}
    # A higher power wins, while a shorter distance time wins.
    with seeded.db.transaction() as c:
        c.execute("UPDATE best_efforts SET value=400 WHERE id='z-power'")
        c.execute("UPDATE best_efforts SET value=90 WHERE id='z-distance'")
    distance, power = activity_context(seeded.db, "subject")["best_efforts"]
    assert distance["rank"] == 1 and power["rank"] == 2


def test_unranked_efforts_keep_pool_counts_and_exclusions_apply_immediately(seeded):
    with seeded.db.transaction() as c:
        add_best(c, "excluded", excluded=1)
        add_best(c, "peer-best", "peer")
        add_best(c, "ineligible", target=400, eligible=0)
    rows = {r["id"]: r for r in activity_context(seeded.db, "subject")["best_efforts"]}
    assert (rows["excluded"]["rank"], rows["excluded"]["ranked_count"]) == (None, 1)
    assert (rows["ineligible"]["rank"], rows["ineligible"]["ranked_count"]) == (None, 0)
    seeded.set_excluded("record", "excluded", False)
    assert activity_context(seeded.db, "subject")["best_efforts"][1]["rank"] == 1
    seeded.delete_activity("peer")
    assert activity_context(seeded.db, "subject")["best_efforts"][1]["ranked_count"] == 1


def test_segment_current_versions_repeated_laps_and_deterministic_ties(seeded):
    with seeded.db.transaction() as c:
        old, current = add_segment(c, current=2)
        add_segment_effort(c, "stale", old, elapsed=1)
        add_segment_effort(c, "a-current", current)
        add_segment_effort(c, "z-current", current, "peer")
        add_segment_effort(c, "lap", current, start=LATER, elapsed=110)
        add_segment_effort(c, "excluded", current, start="2026-01-03", excluded=1)
        add_segment_effort(c, "ineligible", current, start="2026-01-04", eligible=0)
        add_segment_effort(c, "dead", current, "deleted", elapsed=1)
    result = activity_context(seeded.db, "subject")
    assert result["segment_effort_total"] == 4
    first, lap, excluded, ineligible = result["segment_efforts"]
    assert first["segment_version"] == 2
    assert first["segment_id"] == first["segment_name"] == "segment"
    assert (first["rank"], lap["rank"]) == (1, 3)
    assert {r["ranked_count"] for r in result["segment_efforts"]} == {3}
    assert excluded["rank"] is None and ineligible["rank"] is None
    seeded.set_excluded("segment", "a-current", True)
    result = activity_context(seeded.db, "subject")
    assert result["segment_efforts"][0]["rank"] is None
    assert result["segment_efforts"][1]["rank"] == 2
    # A revision hides old efforts immediately, before backfill finishes.
    with seeded.db.transaction() as c:
        c.execute("UPDATE segments SET current_version=3 WHERE id='segment'")
    result = activity_context(seeded.db, "subject")
    assert result["segment_efforts"] == [] and result["segment_effort_total"] == 0


def test_limits_bound_each_effort_collection_independently_and_keep_totals(seeded):
    with seeded.db.transaction() as c:
        version = add_segment(c)[0]
        for i in range(205):
            add_best(c, f"best-{i:03}", target=i)
            start = (datetime.fromisoformat(STAMP) + timedelta(seconds=i)).isoformat()
            add_segment_effort(c, f"lap-{i:03}", version, start=start)
    for limit in (1, 50, 200):
        result = activity_context(seeded.db, "subject", limit)
        assert len(result["best_efforts"]) == len(result["segment_efforts"]) == limit
        assert result["best_effort_total"] == result["segment_effort_total"] == 205
    for limit in (0, 201):
        with pytest.raises(ValueError, match="limit"):
            activity_context(seeded.db, "subject", limit)


def test_route_uses_recent_active_summaries_preserving_analysis_provenance(seeded):
    assert activity_context(seeded.db, "subject")["route"] is None
    analysis = {
        "version": "test-analysis",
        "metrics": {
            "distance_m": {"value": 123, "unit": "m", "method": "synthetic", "coverage": 1.0}
        },
        "warnings": ["synthetic_warning"],
        "splits": {"km": [1]},
        "efforts": [2],
    }
    with seeded.db.transaction() as c:
        c.execute(
            "INSERT INTO routes VALUES (?,?,?,?,?,?,?,?)",
            ("route", "cycling", "Synthetic route", "subject", "[]", 1000, "test-match", STAMP),
        )
        for id_ in ("subject", "peer", "deleted"):
            c.execute("INSERT INTO route_members VALUES (?,?,?)", (id_, "route", "test-match"))
        for i in range(11):
            id_ = f"recent-{i:02}"
            add_activity(c, id_, start=LATER, analysis=analysis if i else None)
            c.execute("INSERT INTO route_members VALUES (?,?,?)", (id_, "route", "test-match"))
    route = activity_context(seeded.db, "subject")["route"]
    assert route["activity_count"] == 13 and route["truncated"]
    assert route["method_version"] == "test-match"
    assert [a["id"] for a in route["activities"]] == [f"recent-{i:02}" for i in range(10)]
    assert route["activities"][0]["analysis"] is None
    assert route["activities"][1]["analysis"] == {
        "version": analysis["version"],
        "metrics": analysis["metrics"],
        "warnings": analysis["warnings"],
    }
    assert set(route["activities"][1]) == {"id", "name", "sport", "start", "end", "analysis"}
    seeded.delete_activity("recent-00")
    assert activity_context(seeded.db, "subject")["route"]["activity_count"] == 12


def test_empty_deleted_and_missing_activities(seeded):
    assert activity_context(seeded.db, "subject") == {
        "activity_id": "subject",
        "best_efforts": [],
        "best_effort_total": 0,
        "segment_efforts": [],
        "segment_effort_total": 0,
        "suggested_segments": [],
        "suggested_segment_total": 0,
        "suggestions_stale": True,
        "route": None,
    }
    for id_ in ("missing", "deleted"):
        with pytest.raises(KeyError):
            activity_context(seeded.db, id_)


def test_context_reads_one_snapshot_during_concurrent_tombstone(seeded, monkeypatch):
    with seeded.db.transaction() as c:
        add_best(c, "subject-best", value=110)
        add_best(c, "peer-best", "peer")
    module = importlib.import_module("skrita.activity_context")
    original = module._best_efforts

    def delete_after_snapshot(*args):
        seeded.delete_activity("peer")
        return original(*args)

    monkeypatch.setattr(module, "_best_efforts", delete_after_snapshot)
    # The initial activity lookup precedes the competing commit, fixing the snapshot.
    assert activity_context(seeded.db, "subject")["best_efforts"][0]["rank"] == 2
    monkeypatch.setattr(module, "_best_efforts", original)
    assert activity_context(seeded.db, "subject")["best_efforts"][0]["rank"] == 1


def test_real_metadata_invalidation_clears_context_immediately(library):
    library.submit(gpx_bytes(), "synthetic.gpx")
    Worker(library).drain()
    id_ = library.list_activities()[0]["id"]
    library.create_segment(id_, 40, 120, "Synthetic segment")
    Worker(library).drain()
    before = activity_context(library.db, id_)
    assert before["best_efforts"] and before["segment_efforts"] and before["route"]
    assert before["route"]["truncated"] is False
    library.update_metadata(id_, MetadataPatch(expected_revision=0, sport="running"))
    after = activity_context(library.db, id_)
    assert after["best_efforts"] == after["segment_efforts"] == []
    assert after["route"] is None
    Worker(library).drain()
    assert activity_context(library.db, id_)["best_efforts"]


def test_api_context_capability_bounds_auth_and_not_found(tmp_path):
    token = "synthetic-test-token"
    app = create_app(Settings(tmp_path / "api", access_token=token))
    with app.state.library.db.transaction() as c:
        add_activity(c, "subject")
        add_activity(c, "deleted", deleted=True)
    with TestClient(app) as client:
        path = "/api/activities/subject/context"
        assert client.get(path).status_code == 401
        assert client.get(path, headers={"Authorization": "Bearer wrong"}).status_code == 401
        headers = {"Authorization": f"Bearer {token}"}
        assert (
            "activity_context"
            in client.get("/api/capabilities", headers=headers).json()["features"]
        )
        response = client.get(path, headers=headers)
        assert response.status_code == 200 and response.json()["activity_id"] == "subject"
        assert response.headers["cache-control"] == "no-store"
        for limit in (0, 201, "no"):
            assert client.get(f"{path}?limit={limit}", headers=headers).status_code == 422
        for id_ in ("missing", "deleted"):
            assert client.get(f"/api/activities/{id_}/context", headers=headers).status_code == 404
