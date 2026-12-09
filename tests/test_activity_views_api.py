from conftest import fit_bytes
from fastapi.testclient import TestClient

from skrita.api import create_app
from skrita.config import Settings
from skrita.metadata import MetadataPatch
from skrita.worker import Worker


def test_preview_and_lap_views_auth_bounds_provenance_metadata_and_deletion(tmp_path):
    token = "synthetic-token-" * 3
    app = create_app(Settings(tmp_path, access_token=token))
    library = app.state.library
    library.submit(fit_bytes(), "fictional.fit")
    Worker(library).drain()
    activity_id = library.list_activities()[0]["id"]
    base = f"/api/activities/{activity_id}"
    headers = {"Authorization": f"Bearer {token}"}
    with TestClient(app) as client:
        capabilities = client.get("/api/capabilities", headers=headers).json()["features"]
        assert {"activity_preview", "activity_lap_stats"} <= set(capabilities)
        for suffix in ("preview", "lap-stats"):
            assert client.get(f"{base}/{suffix}").status_code == 401
            assert (
                client.get(f"/api/activities/missing/{suffix}", headers=headers).status_code == 404
            )
        for limit in (1, 513):
            assert (
                client.get(f"{base}/preview?max_points={limit}", headers=headers).status_code == 422
            )
        preview = client.get(f"{base}/preview?max_points=4", headers=headers).json()
        assert preview["activity_id"] == activity_id
        assert len(preview["points"]) == 4
        assert preview["points"][0]["sample_index"] == 0
        assert preview["points"][-1]["sample_index"] == preview["total_samples"] - 1
        assert preview["preview_version"] == "1.0.0"
        detail = client.get(base, headers=headers).json()
        result = client.get(f"{base}/lap-stats", headers=headers).json()
        assert result["activity_id"] == activity_id
        assert result["version"] == "1.0.0"
        assert result["analysis_version"] == "1.3.0"
        assert result["stream_hash"] == preview["stream_hash"]
        assert result["metadata_revision"] == preview["metadata_revision"] == 0
        assert [lap["source"] for lap in result["laps"]] == detail["laps"]
        assert result["laps"][0]["metrics"]["average_heart_rate_bpm"]["value"] is not None
        assert result["laps"][0]["metrics"]["average_gap_pace_s_per_km"]["value"] is None
        library.update_metadata(activity_id, MetadataPatch(expected_revision=0, sport="running"))
        changed = client.get(f"{base}/lap-stats", headers=headers).json()
        assert changed["metadata_revision"] == 1
        assert changed["stream_hash"] == result["stream_hash"]
        assert changed["laps"][0]["source"] == result["laps"][0]["source"]
        assert changed["laps"][0]["metrics"]["average_gap_pace_s_per_km"]["value"] is not None
        library.delete_activity(activity_id)
        for suffix in ("preview", "lap-stats"):
            assert client.get(f"{base}/{suffix}", headers=headers).status_code == 404
