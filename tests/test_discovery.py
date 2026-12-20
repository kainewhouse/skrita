from conftest import gpx_bytes, track
from fastapi.testclient import TestClient

from skrita.api import create_app
from skrita.config import Settings
from skrita.discovery import results, scan, sketch
from skrita.metadata import MetadataPatch
from skrita.worker import Worker


def populate(library):
    for i in range(3):
        library.submit(gpx_bytes(track(shift_s=86400 * i)), "course.gpx")
    Worker(library).drain()


def test_suggestions_use_directed_distinct_recordings_without_writes(library):
    populate(library)
    same = [row["id"] for row in library.list_activities()]
    for i, coords in enumerate(
        (
            [(x * 5, 0) for x in reversed(range(301))],
            [(x * 5, 50) for x in range(301)],
        )
    ):
        library.submit(gpx_bytes(track(coords=coords, shift_s=(i + 4) * 86400)), "other.gpx")
    Worker(library).drain()
    before = library.records()
    root = library.settings.data_dir
    scan(root, workers=1)
    report = results(library)
    assert not report["stale"]
    assert report["scanned_count"] == report["usable_count"] == 5
    assert report["routes"][0]["activity_ids"] == same
    assert report["suggestions"]
    for item in report["suggestions"]:
        assert item["activity_ids"] == same
        assert item["start_index"] < item["end_index"]
        assert len(item["points"]) <= 160
        assert item["month_counts"] == [3] + [0] * 11
    assert before == library.records()
    with library.db.connect() as db:
        assert db.execute("SELECT count(*) FROM segments").fetchone()[0] == 0
    scan(root, workers=1)
    assert results(library)["suggestions"] == report["suggestions"]
    library.update_metadata(same[0], MetadataPatch(expected_revision=0, name="New label"))
    assert not results(library)["stale"]
    library.delete_activity(same[1])
    assert results(library)["stale"]
    assert not results(library)["suggestions"]


def test_no_gap_bridging_or_multiple_votes_from_one_activity(library):
    broken = track()
    for i in (50, 100, 150, 200, 250):
        broken.samples[i].latitude = None
    assert sketch(broken, "cycling") == []
    library.submit(gpx_bytes(track(coords=[(x * 5, 0) for x in list(range(301)) * 4])), "laps.gpx")
    Worker(library).drain()
    assert scan(library.settings.data_dir, workers=1)["suggestions"] == 0


def test_manual_and_suggested_endpoints(tmp_path):
    app = create_app(Settings(tmp_path))
    lib = app.state.library
    populate(lib)
    scan(tmp_path, workers=1)
    with TestClient(app) as client:
        assert client.post("/api/discovery/scan").status_code == 403
        item = client.get("/api/discovery").json()["suggestions"][0]
        url = f"/api/activities/{item['activity_id']}/segment-geometry"
        args = {k: item[k] for k in ("start_index", "end_index")}
        geometry = client.get(url, params=args | {"max_points": 9}).json()
        indices = {p["sample_index"] for p in geometry["points"]}
        assert {0, 300, *args.values()} <= indices
        assert len(indices) == 9
        assert geometry["stream_hash"] == item["stream_hash"]
        headers = {"X-Skrita-Client": "local"}
        payload = args | {
            "activity_id": item["activity_id"],
            "name": "Bridge",
            "expected_stream_hash": "old",
        }
        assert client.post("/api/segments", headers=headers, json=payload).status_code == 409
        payload.update(expected_stream_hash=item["stream_hash"], expected_sport=item["sport"])
        assert client.post("/api/segments", headers=headers, json=payload).status_code == 201
        Worker(lib).drain()
        segment = client.get("/api/segments").json()[0]
        assert len(client.get(f"/api/segments/{segment['id']}/efforts").json()) == 3


def test_personal_results_profiles_revisions_and_provisional_status(tmp_path):
    app = create_app(Settings(tmp_path))
    lib = app.state.library
    populate(lib)
    scan(tmp_path, workers=1)
    with TestClient(app) as client:
        item = client.get("/api/discovery").json()["suggestions"][0]
        assert "traversals" not in item
        activity = item["activity_id"]
        context = f"/api/activities/{activity}/context"
        hits = client.get(context).json()
        assert not hits["suggestions_stale"] and not hits["segment_efforts"]
        hit = next(e for e in hits["suggested_segments"] if e["segment_id"] == item["id"])
        path = f"/api/segment-results/{item['id']}"
        assert client.get(path).status_code == 404
        data = client.get(path + "?suggested=true").json()
        assert [e["rank"] for e in data["efforts"]] == [1, 2, 3]
        assert data["efforts"][hit["rank"] - 1]["id"] == hit["id"]
        profile = f"{path}/efforts/{hit['id']}?suggested=true"
        detail = client.get(profile).json()
        assert detail["id"] == hit["id"] and 2 <= len(detail["points"]) <= 400
        assert client.get(path + "/efforts/bad?suggested=true").status_code == 404
        lib.update_metadata(activity, MetadataPatch(expected_revision=0, name="Autumn loop"))
        assert "Autumn loop" in {
            e["activity_name"] for e in client.get(path + "?suggested=true").json()["efforts"]
        }
        sid = lib.create_segment(activity, item["start_index"], item["end_index"], "Loop")["id"]
        Worker(lib).drain()
        current = client.get(context).json()
        assert hit not in current["suggested_segments"]
        saved = current["segment_efforts"][0]
        url = f"/api/segment-results/{sid}"
        assert client.get(url + "?suggested=true").status_code == 404
        assert len(client.get(url).json()["efforts"]) == 3
        saved_profile = f"{url}/efforts/{saved['id']}"
        assert client.get(saved_profile).json()["points"] == detail["points"]
        lib.set_excluded("segment", saved["id"], True)
        history = client.get(url).json()["efforts"]
        assert [e["rank"] for e in history if e["rank"]] == [1, 2]
        assert next(e for e in history if e["id"] == saved["id"])["rank"] is None
        lib.create_segment(activity, 14, 87, "Revised loop", sid)
        assert client.get(saved_profile).status_code == 404
        lib.delete_activity(item["activity_ids"][-1])
        assert client.get(profile).status_code == 404
        assert client.get(path + "?suggested=true").status_code == 404
