import os

import pytest
from fastapi.testclient import TestClient

from not_strava.access import create_access_token, read_access_token
from not_strava.api import create_app
from not_strava.cli import execute, parser
from not_strava.config import Settings


def test_token_file_private_exclusive_and_not_in_settings_repr(tmp_path):
    path = tmp_path / "access.token"
    create_access_token(path)
    token = read_access_token(path)
    assert len(token) >= 32
    assert path.stat().st_mode & 0o777 == 0o600
    assert token not in repr(Settings(tmp_path, access_token=token))
    with pytest.raises(FileExistsError):
        create_access_token(path)
    os.chmod(path, 0o644)
    with pytest.raises(ValueError, match="private"):
        read_access_token(path)
    os.chmod(path, 0o600)
    path.write_text("short")
    with pytest.raises(ValueError, match="at least"):
        read_access_token(path)


def test_authenticated_server_protects_api_exports_docs_and_writes(tmp_path):
    token = "t" * 43
    app = create_app(
        Settings(tmp_path, access_token=token, allowed_hosts=("testserver", "library.example"))
    )
    with TestClient(app) as client:
        for path in (
            "/api/status",
            "/api/activities",
            "/api/capabilities",
            "/docs",
            "/openapi.json",
            "/api/activities/id/original",
        ):
            assert client.get(path).status_code == 401
            assert client.get(path, headers={"Authorization": "Bearer wrong"}).status_code == 401
        headers = {"Authorization": f"Bearer {token}"}
        capabilities = client.get("/api/capabilities", headers=headers)
        assert capabilities.status_code == 200
        assert capabilities.json()["authentication_required"]
        assert capabilities.json()["api_version"] == 1
        assert len(capabilities.json()["library_id"]) == 32
        assert client.post("/api/rebuild", headers=headers).status_code == 403
        headers["X-Not-Strava-Client"] = "local"
        assert client.post("/api/rebuild", headers=headers).status_code == 202
        assert (
            client.post(
                "/api/rebuild", headers=headers | {"Origin": "https://other.example"}
            ).status_code
            == 403
        )
        assert (
            client.get("/api/status", headers=headers | {"Host": "other.example"}).status_code
            == 400
        )
        assert (
            client.get("/api/status", headers=headers | {"Host": "library.example"}).status_code
            == 200
        )


@pytest.mark.parametrize(
    "extra", [[], ["--allow-host", "library.example"], ["--tls-cert", "certificate.pem"]]
)
def test_cli_refuses_unprotected_network_binding(tmp_path, extra):
    args = parser().parse_args(["--data-dir", str(tmp_path), "serve", "--host", "0.0.0.0", *extra])
    with pytest.raises(ValueError):
        execute(args)
