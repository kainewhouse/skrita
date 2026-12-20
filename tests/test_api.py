import pytest
from conftest import gpx_bytes
from fastapi.testclient import TestClient

from skrita.api import create_app
from skrita.config import Settings
from skrita.worker import Worker


@pytest.fixture
def client(tmp_path):
    app = create_app(Settings(tmp_path / "api"))
    with TestClient(app) as client:
        yield client


def test_api_import_analyze_inspect_export_and_tombstone(client):
    headers = {"X-Skrita-Client": "local"}
    response = client.post("/api/imports?filename=ride.gpx", content=gpx_bytes(), headers=headers)
    assert response.status_code == 202
    Worker(client.app.state.library).drain()
    activities = client.get("/api/activities").json()
    assert len(activities) == 1
    assert len(client.get("/api/activities?sport=").json()) == 1
    id_ = activities[0]["id"]
    detail = client.get(f"/api/activities/{id_}").json()
    assert detail["sample_count"] == 301
    assert client.get(f"/api/activities/{id_}/stream?limit=10").json()["total"] == 301
    assert client.get(f"/api/activities/{id_}/original").content == gpx_bytes()
    assert client.get(f"/api/activities/{id_}/export").json()["schema_version"] == 1
    segment = client.post(
        "/api/segments",
        json={"activity_id": id_, "name": "Test", "start_index": 40, "end_index": 120},
        headers=headers,
    )
    assert segment.status_code == 201
    Worker(client.app.state.library).drain()
    efforts = client.get(f"/api/segments/{segment.json()['id']}/efforts").json()
    assert len(efforts) == 1
    assert client.get("/api/records").json()
    assert client.get("/api/summary?timezone=America/Denver").json()["activity_count"] == 1
    assert client.delete(f"/api/activities/{id_}", headers=headers).status_code == 200
    assert client.get(f"/api/activities/{id_}").status_code == 404
    assert client.get("/api/records").json() == []
    assert client.post(f"/api/activities/{id_}/restore", headers=headers).status_code == 200
    Worker(client.app.state.library).drain()
    assert client.get(f"/api/activities/{id_}").status_code == 200


def test_local_boundary_and_input_validation(client):
    assert client.post("/api/rebuild").status_code == 403
    assert (
        client.post(
            "/api/rebuild",
            headers={"Origin": "https://evil.example", "X-Skrita-Client": "local"},
        ).status_code
        == 403
    )
    assert client.get("/api/status", headers={"Host": "evil.example"}).status_code == 400
    assert client.get("/api/activities?limit=50000").status_code == 422
    assert client.get("/api/summary?timezone=Invalid/Zone").status_code == 422
    assert client.get("/api/activities/missing").status_code == 404
    assert client.get("/").status_code == 200
    assert "frame-ancestors 'none'" in client.get("/").headers["content-security-policy"]
    assert client.get("/static/app.js").status_code == 200
    assert client.get("/static/secrets.env").status_code == 404
    assert client.get("/api/status").json()["garmin"]["state"] == "not_connected"


def test_bounded_stream_upload(tmp_path):
    app = create_app(Settings(tmp_path / "small", max_file_bytes=16))
    with TestClient(app) as client:
        response = client.post(
            "/api/imports?filename=large.gpx",
            content=b"x" * 17,
            headers={"X-Skrita-Client": "local"},
        )
        assert response.status_code == 413


def test_metadata_and_reparse_api(client):
    headers = {"X-Skrita-Client": "local"}
    imported = client.post(
        "/api/imports?filename=ride.gpx", content=gpx_bytes(), headers=headers
    ).json()
    Worker(client.app.state.library).drain()
    id_ = client.get("/api/activities").json()[0]["id"]
    path = f"/api/activities/{id_}/metadata"
    assert client.get(path).json()["revision"] == 0
    assert "running" in client.get("/api/sports").json()["categories"]
    assert (
        client.patch(
            path, json={"expected_revision": 0, "sport": "running"}, headers=headers
        ).status_code
        == 200
    )
    assert client.get("/api/records").json() == []
    assert (
        client.patch(
            path, json={"expected_revision": 0, "name": "Stale"}, headers=headers
        ).status_code
        == 409
    )
    assert (
        client.patch(
            path, json={"expected_revision": 1, "sport": "typo"}, headers=headers
        ).status_code
        == 422
    )
    assert client.patch(path, json={"sport": "running"}, headers=headers).status_code == 422
    Worker(client.app.state.library).drain()
    detail = client.get(f"/api/activities/{id_}").json()
    assert detail["sport"] == "running"
    assert detail["source_metadata"]["sport"] == "cycling"
    assert detail["analysis_input"]["metadata_revision"] == 1
    assert client.get(f"/api/activities/{id_}/export").json()["sport"] == "cycling"
    assert (
        client.post(f"/api/imports/{imported['import_hash']}/reparse", headers=headers).status_code
        == 202
    )
    Worker(client.app.state.library).drain()
    assert len(client.get(f"/api/activities/{id_}/history").json()["canonical_revisions"]) == 2


def test_training_api_missing_settings_history_and_daily_series(client):
    headers = {"X-Skrita-Client": "local"}
    client.post("/api/imports?filename=ride.gpx", content=gpx_bytes(), headers=headers)
    Worker(client.app.state.library).drain()
    id_ = client.get("/api/activities").json()[0]["id"]
    assert client.get(f"/api/activities/{id_}/training").json()["result"]["load"] is None
    settings = client.get("/api/training/settings").json()
    assert settings["plan"]["profiles"] == []
    settings["plan"]["profiles"] = [
        {"effective_from": "2026-01-01", "resting_bpm": 60, "maximum_bpm": 160}
    ]
    body = {"expected_revision": settings["revision"], "plan": settings["plan"]}
    assert client.put("/api/training/settings", json=body, headers=headers).status_code == 200
    assert client.put("/api/training/settings", json=body, headers=headers).status_code == 409
    Worker(client.app.state.library).drain()
    assert client.get(f"/api/activities/{id_}/training").json()["result"]["load"] == 20
    assert len(client.get("/api/training/settings/history").json()) == 2
    series = client.get("/api/training/series?start=2026-01-01&end=2026-01-03")
    assert series.status_code == 200
    assert series.json()["days"][0]["load"] == 20
    assert series.json()["days"][1]["load"] == 0
    assert client.get("/api/training/series?start=2026-01-02&end=2026-01-01").status_code == 422


def test_display_name_api_preserves_results_and_exposes_edit_revision(client):
    headers = {"X-Skrita-Client": "local"}
    client.post("/api/imports?filename=ride.gpx", content=gpx_bytes(), headers=headers)
    Worker(client.app.state.library).drain()
    activity_id = client.get("/api/activities").json()[0]["id"]
    path = f"/api/activities/{activity_id}"
    before = client.get(path).json()
    exports = {
        fmt: client.get(f"{path}/export/{fmt}")
        for fmt in ("gpx", "tcx", "geojson", "kml", "csv", "original")
    }
    assert "display_names" in client.get("/api/capabilities").json()["features"]
    response = client.patch(
        path + "/metadata", json={"expected_revision": 0, "name": "New name"}, headers=headers
    )
    assert response.status_code == 200
    after = client.get(path).json()
    assert after["metadata_revision"] == 1
    assert after["name"] == "New name"
    assert after["analysis"] == before["analysis"]
    assert after["analysis_input"] == before["analysis_input"]
    assert client.get(path + "/metadata").json()["revision"] == 1

    for fmt, original in exports.items():
        download = client.get(f"{path}/export/{fmt}")
        assert download.status_code == original.status_code == 200
        assert download.content == original.content
        assert download.headers["content-disposition"] == original.headers["content-disposition"]
    assert client.get("/api/activities/search?q=New%20name").json()["total"] == 1
