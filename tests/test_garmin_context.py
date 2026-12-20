import gzip
import json
from datetime import UTC, datetime, timedelta

from conftest import gpx_bytes
from fastapi.testclient import TestClient

from skrita.api import create_app
from skrita.config import Settings
from skrita.garmin_context import source_stats
from skrita.models import Activity, Sample
from skrita.terrain import terrain_legs
from skrita.worker import Worker


def test_device_allowlist_and_sport_specific_fields():
    source = {
        "aerobicTrainingEffect": 0,
        "anaerobicTrainingEffect": -1,
        "avgFlow": 3,
        "grit": 52,
        "activityTrainingLoad": True,
        "trainingEffectLabel": "UNKNOWN",
        "ownerFullName": "Forbidden",
        "averageRunningCadenceInStepsPerMinute": 158,
    }
    detail = {
        "summaryDTO": {
            "trainingEffect": 3.7,
            "strideLength": 993,
            "verticalOscillation": 8.3,
            "groundContactTime": 265,
        },
        "splitSummaries": [
            {"splitType": "INTERVAL_ACTIVE", "duration": 70},
            {"splitType": "RWD_WALK", "duration": 20},
            {"splitType": "RWD_RUN", "duration": 50},
        ],
    }
    run = source_stats("running", source, detail)
    assert run["values"] == {
        "aerobic": 3.7,
        "vertical_cm": 8.3,
        "contact_ms": 265,
        "cadence_spm": 158,
    }
    assert [p["kind"] for p in run["phases"]] == ["walk", "run"]
    ride = source_stats("cycling", source, {})
    assert ride["values"] == {"aerobic": 0, "flow": 3, "grit": 52}
    assert not ride["effect"] and not ride["phases"]
    assert source_stats("swimming", {}, {"summaryDTO": {"averageSWOLF": 38}})["values"] == {
        "swolf": 38
    }
    assert source_stats("training", {"totalReps": 30}, {})["values"] == {"reps": 30}


def test_read_only_activity_and_coverage(tmp_path):
    app = create_app(Settings(tmp_path))
    lib = app.state.library
    sub = lib.submit(
        gpx_bytes(), "course.gpx", provider="garmin", account="personal", external_id="one"
    )
    Worker(lib).drain()
    aid = lib.list_activities()[0]["id"]
    listing = {"activityType": {"typeKey": "mountain_biking"}, "ownerId": "forbidden"}
    detail = {
        "summaryDTO": {"grit": 48.2, "avgFlow": 3.1, "leftBalance": 48.0, "startLatitude": 42.123},
        "metadataDTO": {"serialNumber": "forbidden"},
    }
    with lib.db.transaction() as c:
        c.execute(
            "INSERT INTO provider_summaries VALUES ('garmin','personal','one',?,'test')",
            (json.dumps(listing),),
        )
        c.execute(
            "INSERT INTO garmin_data VALUES ('activity','one',200,?,'test',1)",
            (gzip.compress(json.dumps(detail).encode()),),
        )
    with TestClient(app) as client:
        result = client.get(f"/api/activities/{aid}").json()
        assert result["sport"] == "cycling" and result["display_sport"] == "mountain_biking"
        assert result["garmin"]["values"] == {"grit": 48.2, "flow": 3.1, "left_balance": 48.0}
        assert "forbidden" not in json.dumps(result)
        assert client.get("/api/garmin/coverage").json()["details"] == 1
        assert client.get("/api/garmin/trends?end=0001-01-01").status_code == 422
        assert client.get("/api/garmin/trends?end=2026-12-01&span=bogus").status_code == 422
        assert client.get("/api/garmin/trends?end=2026-12-01&span=1yr").json()["span"] == "1yr"
        assert (
            client.get("/api/garmin/trends?end=2026-12-01").json()["metrics"]["hrv"]["count"] == 0
        )
        with lib.db.transaction() as c:
            c.execute("UPDATE garmin_data SET payload=?", (b"damaged archive",))
        result = client.get(f"/api/activities/{aid}").json()
        assert result["display_sport"] == "mountain_biking" and result["garmin"] is None
        with lib.db.transaction() as c:
            c.execute(
                "UPDATE provider_summaries SET summary_json=?",
                (json.dumps(listing | {"isParent": True}),),
            )
        assert client.get("/api/activities/search?sport=mountain_biking").json()["total"] == 0
        with lib.db.transaction() as c:
            c.execute("UPDATE provider_summaries SET summary_json=?", (json.dumps(listing),))
            c.execute(
                "UPDATE garmin_data SET payload=?", (gzip.compress(json.dumps(detail).encode()),)
            )
            c.execute(
                """INSERT INTO activities(id,import_hash,session_index,name,sport,stream_path,stream_hash,parser_version,created_at)
                      VALUES('child',?,1,'second','cycling','unused','unused','1','test')""",
                (sub["import_hash"],),
            )
        result = client.get(f"/api/activities/{aid}").json()
        assert result["garmin"] is None and result["display_sport"] is None
        assert client.get("/api/activities/search?sport=mountain_biking").json()["total"] == 0


def test_terrain_reversal_and_continuity():
    start = datetime(2026, 1, 1, tzinfo=UTC)

    def route(z):
        return Activity(
            name="Tour",
            sport="alpine_skiing",
            source_format="fit",
            parser_version="test",
            samples=[
                Sample(time=start + timedelta(seconds=i), altitude_m=h) for i, h in enumerate(z)
            ],
        )

    heights = list(range(101)) + list(range(99, 0, -1))
    tour = route(heights)
    result = terrain_legs(tour)
    assert result["total"] == 2
    assert result["legs"][0]["rise_m"] > 95 and result["legs"][1]["rise_m"] < -95
    assert result["legs"][1]["start"] == result["legs"][0]["end"]
    assert terrain_legs(route([0, 1, 0, 10] * 100))["total"] == 0
    # A sensor jump must break the block before smoothing to avoid phantom climbs.
    assert terrain_legs(route([0] * 120 + [300] * 120))["total"] == 0
    assert terrain_legs(route([0] * 120 + [None] + [300] * 120))["total"] == 0
    assert terrain_legs(route(heights * 5))["total"] == 10
    for i, s in enumerate(tour.samples):
        s.part = i // 25
    assert terrain_legs(tour)["total"] == 0
