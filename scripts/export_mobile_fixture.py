"""Regenerate the iPhone contract/demo fixture from an isolated synthetic server."""

import json
import tempfile
from pathlib import Path

from fastapi.testclient import TestClient

from not_strava.api import create_app
from not_strava.config import Settings
from not_strava.demo import seed


def main():
    with tempfile.TemporaryDirectory(prefix="not-strava-mobile-fixture-") as temporary:
        app = create_app(Settings(Path(temporary)))
        seed(app.state.library)
        with TestClient(app) as client:
            wire = {
                key: client.get(f"/api/{key}").json()
                for key in ("capabilities", "activities", "records", "segments", "status")
            }
        wire["capabilities"]["library_id"] = "synthetic-demo"
        wire["segments"][0]["id"] = "8d7348de-23f6-5689-a5a1-300b87be7178"
        path = (
            Path(__file__).resolve().parents[1]
            / "mobile/ios/Sources/NotStravaCore/Resources/demo-library.json"
        )
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(wire, indent=2, sort_keys=True) + "\n")
        print(f"Wrote synthetic mobile fixture: {path}")


if __name__ == "__main__":
    main()
