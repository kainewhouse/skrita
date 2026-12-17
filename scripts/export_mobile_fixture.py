"""Regenerate the iPhone contract/demo fixture from an isolated synthetic server."""

import json
import tempfile
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid5

from fastapi.testclient import TestClient

from skrita.api import create_app
from skrita.config import Settings
from skrita.demo import seed, seed_home
from skrita.home import RANGES
from skrita.worker import Worker


def lap_recording():
    """A separate fictional FIT contract fixture with two actual source laps."""
    from garmin_fit_sdk import Encoder, Profile

    encoder = Encoder()
    start = datetime(2026, 2, 1, 12, tzinfo=UTC)

    def write(kind, **values):
        encoder.on_mesg(Profile["mesg_num"][kind], values)

    write("FILE_ID", type="activity", manufacturer="development", product=1, time_created=start)
    write("EVENT", timestamp=start, event="timer", event_type="start")
    for second in range(21):
        write(
            "RECORD",
            timestamp=start + timedelta(seconds=second),
            distance=second * 5,
            altitude=100,
            heart_rate=140,
            cadence=80,
            power=0,
        )
    for second in (10, 20):
        write(
            "LAP",
            start_time=start + timedelta(seconds=second - 10),
            timestamp=start + timedelta(seconds=second),
            total_elapsed_time=10,
            total_timer_time=10,
            total_distance=50,
        )
    end = start + timedelta(seconds=20)
    write("EVENT", timestamp=end, event="timer", event_type="stop_all")
    write(
        "SESSION",
        start_time=start,
        timestamp=end,
        sport="running",
        total_elapsed_time=20,
        total_timer_time=20,
        total_distance=100,
        first_lap_index=0,
        num_laps=2,
    )
    return bytes(encoder.close())


def steady_run() -> bytes:
    """A fictional flat 6 km run at 3 m/s: long enough to support short predictions."""
    start = datetime(2026, 1, 20, 12, tzinfo=UTC)
    points = "".join(
        f"<Trackpoint><Time>{(start + timedelta(seconds=s)).isoformat()}</Time>"
        f"<AltitudeMeters>100</AltitudeMeters><DistanceMeters>{s * 3}</DistanceMeters></Trackpoint>"
        for s in range(0, 2001, 5)
    )
    return (
        '<TrainingCenterDatabase xmlns="http://www.garmin.com/xmlschemas/'
        'TrainingCenterDatabase/v2"><Activities><Activity Sport="Running"><Id>steady</Id>'
        f'<Lap StartTime="{start.isoformat()}"><Track>{points}</Track></Lap>'
        "</Activity></Activities></TrainingCenterDatabase>"
    ).encode()


def synthetic_jpeg(width: int, height: int) -> bytes:
    """Structurally valid, metadata-free synthetic JPEG bytes (contract shape only)."""

    def segment(marker: int, payload: bytes) -> bytes:
        return bytes([0xFF, marker]) + (len(payload) + 2).to_bytes(2, "big") + payload

    frame = b"\x08" + height.to_bytes(2, "big") + width.to_bytes(2, "big") + b"\x01\x01\x11\x00"
    return (
        b"\xff\xd8"
        + segment(0xE0, b"JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00")
        + segment(0xDB, b"\x00" + bytes(range(64)))
        + segment(0xC0, frame)
        + segment(0xDA, b"\x01\x01\x00\x00\x3f\x00")
        + b"\x12\x34\xff\xd9"
    )


def photos_contract(client: TestClient, activity_id: str) -> dict:
    """Photo list contract: one complete photo and one without derivatives (added after
    the demo library export so demo summaries stay photo-free)."""
    headers = {"X-Skrita-Client": "local"}
    path = f"/api/activities/{activity_id}/photos"
    first = client.post(
        path,
        content=synthetic_jpeg(1600, 1200),
        headers=headers,
        params={"captured_at": "2026-01-01T13:05:00+00:00"},
    ).json()
    client.put(f"{path}/{first['id']}/display", content=synthetic_jpeg(1600, 1200), headers=headers)
    client.put(f"{path}/{first['id']}/thumbnail", content=synthetic_jpeg(400, 300), headers=headers)
    client.post(path, content=synthetic_jpeg(800, 600), headers=headers)
    listing = client.get(path).json()
    for photo in listing["photos"]:
        photo["created_at"] = "2026-01-02T00:00:00+00:00"
    return listing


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
                    "lap_stats": client.get(f"/api/activities/{activity['id']}/lap-stats").json(),
                    "power": client.get(f"/api/activities/{activity['id']}/power").json(),
                }
                for activity in wire["activities"]
            }
            # Keyset search contract: two of the three demo rides plus a cursor.
            search_contract = client.get("/api/activities/search?limit=2").json()
            wire["training"] = client.get(
                "/api/training/series?start=2026-01-01&end=2026-02-15"
            ).json()
            power_contract = {
                "curve": client.get("/api/power/curve").json(),
                "ftp": client.get("/api/power/ftp").json(),
            }
            # Keep the three-activity app demo stable; this additional contract
            # recording is used only for typed lap tests, not the demo library.
            app.state.library.submit(lap_recording(), "fictional-lap-contract.fit")
            Worker(app.state.library).drain()
            lap_id = next(
                a["id"] for a in app.state.library.list_activities() if a["id"] not in details
            )
            lap_contract = client.get(f"/api/activities/{lap_id}/lap-stats").json()
            app.state.library.submit(steady_run(), "fictional-steady-run.tcx")
            Worker(app.state.library).drain()
            predictions = client.get("/api/pace/predictions?as_of=2026-01-31").json()
            run_id = predictions["predictions"][0]["source"]["activity_id"]
            pace_contract = {
                "predictions": predictions,
                "activity": client.get(f"/api/activities/{run_id}/pace").json(),
            }
            photo_contract = photos_contract(client, wire["activities"][0]["id"])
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
            bundle["lap_stats"]["stream_hash"] = "synthetic-demo"
        path.with_name("demo-details.json").write_text(
            json.dumps(details, indent=2, sort_keys=True) + "\n"
        )
        lap_contract["stream_hash"] = "synthetic-demo"
        lap_path = path.parents[3] / "Tests/SkritaCoreTests/Resources/lap-contract.json"
        lap_path.parent.mkdir(parents=True, exist_ok=True)
        lap_path.write_text(json.dumps(lap_contract, indent=2, sort_keys=True) + "\n")
        lap_path.with_name("search-contract.json").write_text(
            json.dumps(search_contract, indent=2, sort_keys=True) + "\n"
        )
        lap_path.with_name("power-contract.json").write_text(
            json.dumps(power_contract, indent=2, sort_keys=True) + "\n"
        )
        lap_path.with_name("pace-contract.json").write_text(
            json.dumps(pace_contract, indent=2, sort_keys=True) + "\n"
        )
        lap_path.with_name("photos-contract.json").write_text(
            json.dumps(photo_contract, indent=2, sort_keys=True) + "\n"
        )
        path.with_name("demo-home.json").write_text(
            json.dumps(home_fixture(), indent=1, sort_keys=True) + "\n"
        )
        print(f"Wrote synthetic mobile fixtures: {path.parent}")


HOME_AS_OF = "2026-04-15"
HOME_TIMEZONE = "America/Denver"


def home_fixture() -> dict:
    """Home cards from a separate fictional multi-sport library at a fixed date."""
    with tempfile.TemporaryDirectory(prefix="skrita-home-fixture-") as temporary:
        app = create_app(Settings(Path(temporary)))
        seed_home(app.state.library, date.fromisoformat(HOME_AS_OF))
        params = {"tz": HOME_TIMEZONE, "as_of": HOME_AS_OF}
        with TestClient(app) as client:
            overall = client.get("/api/home", params=params).json()
            sports = [None, *(s["sport"] for s in overall["sports"])]
            result = {"as_of": HOME_AS_OF, "timezone": HOME_TIMEZONE, "home": {}, "progress": {}}
            for sport in sports:
                key = sport or "all"
                query = params | ({"sport": sport} if sport else {})
                result["home"][key] = client.get("/api/home", params=query).json()
                result["progress"][key] = {
                    range_: client.get("/api/progress", params=query | {"range": range_}).json()
                    for range_ in RANGES
                }
    return result


if __name__ == "__main__":
    main()
