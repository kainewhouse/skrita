"""Training calendar HTTP contract: validation and advertised capability."""

from fastapi.testclient import TestClient

from skrita.api import create_app
from skrita.config import Settings


def test_training_calendar_http_contract(tmp_path):
    with TestClient(create_app(Settings(tmp_path / "library"))) as client:
        assert "training_log" in client.get("/api/capabilities").json()["features"]
        for route in ("log", "calendar"):
            path = "/api/training/" + route
            params = {"year": 2024, "month": 2}
            response = client.get(path, params=params)
            assert response.status_code == 200
            assert response.json()["totals"]["count"] == 0
            assert client.get(path, params=params | {"year": 1}).status_code == 422
            assert client.get(path, params=params | {"year": 9999}).status_code == 422
            assert client.get(path, params=params | {"tz": "Not/AZone"}).status_code == 422
        for params in ({"year": 2024, "month": 13}, {"year": 2024, "month": 2, "limit": 101}):
            assert client.get("/api/training/log", params=params).status_code == 422
