"""Regenerate the iPhone contract/demo fixture from an isolated synthetic server."""

import json
import tempfile
from pathlib import Path
from uuid import UUID, uuid5

from fastapi.testclient import TestClient

from skrita.api import create_app
from skrita.config import Settings
from skrita.demo import seed


def main():
    with tempfile.TemporaryDirectory(prefix="skrita-mobile-fixture-") as temporary:
        app = create_app(Settings(Path(temporary)))
        seed(app.state.library)
        with TestClient(app) as client:
            wire = {
                key: client.get(f"/api/{key}").json()
                for key in ("capabilities", "activities", "records", "segments", "status")
            }
            details = {
                activity["id"]: {
                    "detail": client.get(f"/api/activities/{activity['id']}").json(),
                    "charts": client.get(
                        f"/api/activities/{activity['id']}/charts?max_points=120"
                    ).json(),
                    "training": client.get(f"/api/activities/{activity['id']}/training").json(),
                    "context": client.get(f"/api/activities/{activity['id']}/context").json(),
                }
                for activity in wire["activities"]
            }
            wire["training"] = client.get(
                "/api/training/series?start=2026-01-01&end=2026-02-15"
            ).json()
        wire["capabilities"]["library_id"] = "synthetic-demo"
        segment_id = "8d7348de-23f6-5689-a5a1-300b87be7178"
        wire["segments"][0]["id"] = segment_id
        wire["segments"][0]["created_at"] = "2026-01-01T12:00:00+00:00"
        # Segment definitions have generated IDs/timestamps. Normalize both
        # sides of the demo relationship, including effort IDs, reproducibly.
        for activity_id, bundle in details.items():
            for effort in bundle["context"]["segment_efforts"]:
                effort["segment_id"] = segment_id
                effort["id"] = str(
                    uuid5(UUID(segment_id), f"{activity_id}:{effort['start']}:{effort['end']}")
                )
        path = (
            Path(__file__).resolve().parents[1]
            / "mobile/ios/Sources/SkritaCore/Resources/demo-library.json"
        )
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(wire, indent=2, sort_keys=True) + "\n")
        # Only fields consumed by the native contract. Drop nondeterministic
        # library/stream provenance and unused detail metadata from this demo.
        for bundle in details.values():
            bundle["detail"] = {
                k: bundle["detail"][k]
                for k in ("id", "analysis", "laps", "source_format", "source_summary")
            }
            bundle["charts"] = {
                k: v
                for k, v in bundle["charts"].items()
                if k not in {"stream_hash", "metadata_revision"}
            }
            bundle["training"].pop("input", None)
        path.with_name("demo-details.json").write_text(
            json.dumps(details, indent=2, sort_keys=True) + "\n"
        )
        print(f"Wrote synthetic mobile fixtures: {path.parent}")


if __name__ == "__main__":
    main()
