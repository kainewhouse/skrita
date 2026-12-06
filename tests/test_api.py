import pytest
from conftest import gpx_bytes
from fastapi.testclient import TestClient

from not_strava.api import create_app
from not_strava.config import Settings
from not_strava.worker import Worker


@pytest.fixture
def client(tmp_path):
    app = create_app(Settings(tmp_path / "api"))
    with TestClient(app) as client:
        yield client


def test_api_import_analyze_inspect_export_and_tombstone(client):
    headers = {"X-Not-Strava-Client": "local"}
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
            headers={"Origin": "https://evil.example", "X-Not-Strava-Client": "local"},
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
    assert client.get("/api/status").json()["garmin"]["state"] == "not_configured"


def test_bounded_stream_upload(tmp_path):
    app = create_app(Settings(tmp_path / "small", max_file_bytes=16))
    with TestClient(app) as client:
        response = client.post(
            "/api/imports?filename=large.gpx",
            content=b"x" * 17,
            headers={"X-Not-Strava-Client": "local"},
        )
        assert response.status_code == 413


def test_metadata_and_reparse_api(client):
    headers = {"X-Not-Strava-Client": "local"}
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
