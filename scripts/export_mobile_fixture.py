"""Regenerate the iPhone contract/demo fixture from an isolated synthetic server."""

import json
import tempfile
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

from demo_library import AS_OF, FETCHED_AT, TIMEZONE, seed_demo_library
from fastapi.testclient import TestClient

from skrita.api import create_app
from skrita.coach import CoachService
from skrita.config import Settings
from skrita.demo import seed
from skrita.home import RANGES
from skrita.library import Library
from skrita.session_log import EntryInput, SessionLog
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


# Decimal places kept in the app bundle, by unit. Rounding only shortens the files.
DECIMALS = {"latitude": 5, "longitude": 5, "load": 2, "known_load": 2}
RECENT = 8  # newest activities keep finer charts


def compact(value, key=""):
    """Round floats and drop what the app never reads, so the bundled demo stays small."""
    if isinstance(value, float):
        return round(value, DECIMALS.get(key, 3 if abs(value) < 10 else 1))
    if isinstance(value, dict):
        if key == "metrics":  # an absent metric and one without a value look the same
            value = {k: v for k, v in value.items() if v.get("value", v) is not None}
        # An effort's `details` record how it was measured; elsewhere the key can be a count.
        return {
            k: compact(v, k)
            for k, v in value.items()
            if k != "details" or not isinstance(v, dict | list)
        }
    if isinstance(value, list):
        if key in {"points", "km", "mi"}:
            value = [{k: v for k, v in row.items() if v is not None} for row in value]
        return [compact(v, key) for v in value]
    return value


def write_rows(path: Path, rows: dict):
    """One top-level entry per line: small, and a change shows which entry moved."""
    lines = (
        f"{json.dumps(k)}:{json.dumps(v, sort_keys=True, separators=(',', ':'), ensure_ascii=False)}"
        for k, v in sorted(rows.items())
    )
    path.write_text("{\n" + ",\n".join(lines) + "\n}\n")


def contracts() -> dict[str, dict]:
    """Typed API contracts for the Swift tests, from the three-ride web demo."""
    with tempfile.TemporaryDirectory(prefix="skrita-contract-fixture-") as temporary:
        app = create_app(Settings(Path(temporary)))
        seed(app.state.library)
        with TestClient(app) as client:
            ride = client.get("/api/activities").json()[0]["id"]
            # Keyset search contract: two of the three rides plus a cursor.
            search = client.get("/api/activities/search?limit=2").json()
            power = {
                "curve": client.get("/api/power/curve").json(),
                "ftp": client.get("/api/power/ftp").json(),
            }
            known = {a["id"] for a in app.state.library.list_activities()}
            app.state.library.submit(lap_recording(), "fictional-lap-contract.fit")
            Worker(app.state.library).drain()
            lap_id = next(
                a["id"] for a in app.state.library.list_activities() if a["id"] not in known
            )
            laps = client.get(f"/api/activities/{lap_id}/lap-stats").json()
            laps["stream_hash"] = "synthetic-demo"
            app.state.library.submit(steady_run(), "fictional-steady-run.tcx")
            Worker(app.state.library).drain()
            predictions = client.get("/api/pace/predictions?as_of=2026-01-31").json()
            run_id = predictions["predictions"][0]["source"]["activity_id"]
            pace = {
                "predictions": predictions,
                "activity": client.get(f"/api/activities/{run_id}/pace").json(),
            }
            photos = photos_contract(client, ride)
    return {
        "lap-contract": laps,
        "search-contract": search,
        "power-contract": power,
        "pace-contract": pace,
        "photos-contract": photos,
    }


def months_back(day: date, count: int) -> date:
    """The phone's calendar arithmetic for a window of whole months ending on ``day``."""
    index = day.year * 12 + day.month - 1 - count
    return date(index // 12, index % 12 + 1, day.day) + timedelta(days=1)


def coach_note() -> dict:
    """A note written by hand for the fictional library, in the shape a model returns."""
    plan = [
        (
            "easy",
            30,
            "Your ride is done. If you have energy left, do 30 minutes of basic strength work: "
            "squats, hinges, a push and a pull.",
            "No strength work was recorded in four weeks.",
        ),
        (
            "easy",
            45,
            "Run at a pace where you could hold a conversation the whole way.",
            "Too much of your recent time was hard, so this one stays gentle.",
        ),
        (
            "moderate",
            60,
            "Ride steadily, with the climbs at an effort you could keep up for an hour.",
            "It keeps the week inside its range after an easy day.",
        ),
    ]
    return {
        "headline": "Recovery looks good. Keep the rest of the week mostly easy.",
        "summary": "Your overnight HRV, a recovery sign, is at its usual level, so the training is "
        "going in well. You have built up quickly, with load up 66% on the previous twelve weeks. "
        "Holding steady now lets your body catch up. The simplest change is to make your easy "
        "days easier.",
        "days": [
            {
                "date": (AS_OF + timedelta(days=n)).isoformat(),
                "effort": effort,
                "minutes": minutes,
                "run_distance": None,
                "session": session,
                "why": why,
            }
            for n, (effort, minutes, session, why) in enumerate(plan)
        ],
        "watch": "If your HRV drops for two mornings without a big day before it, take a rest day "
        "and check your sleep.",
        "version": "1.0.0",
        "as_of": AS_OF.isoformat(),
        "created_at": f"{AS_OF}T12:40:00+00:00",
        "model": "Example note",
        "skipped": [],
        "units": "imperial",
    }


def demo_log() -> list[EntryInput]:
    """Two fictional entries: a session without the watch and a plan."""
    return [
        EntryInput(day=AS_OF - timedelta(days=2), text="Mobility and easy rowing", minutes=25),
        EntryInput(
            day=AS_OF + timedelta(days=1), text="Squats, rows and calf raises", strength=True
        ),
    ]


def demo_files() -> dict[str, dict]:
    """Everything the app's demo shows, answered by a server over one fictional library.

    ``demo-responses`` maps a request to its response. ``DemoTransport`` (DemoServer.swift)
    looks requests up by the same keys, so keep both in step.
    """
    today = AS_OF.isoformat()
    with tempfile.TemporaryDirectory(prefix="skrita-demo-fixture-") as temporary:
        library = Library(Settings(Path(temporary)))
        coach = CoachService(library, providers=())
        coach._store(note=coach_note())
        app = create_app(library.settings, coach=coach)
        seed_demo_library(app.state.library)
        log = SessionLog(library.db)
        log.set_about(
            "Training for a long gravel ride in June. Lift twice a week, usually without the watch."
        )
        for entry in demo_log():
            log.add(entry)
        with TestClient(app) as client:

            def get(path: str, **query):
                answer = client.get(path, params=query)
                answer.raise_for_status()
                return answer.json()

            wire = {
                "capabilities": get("/api/capabilities"),
                "activities": get("/api/activities/search", limit=200)["items"],
                "records": get("/api/records"),
                "segments": get("/api/segments"),
                "status": get("/api/status"),
                "training": get(
                    "/api/training/series", start=str(AS_OF - timedelta(days=119)), end=today
                ),
            }
            wire["capabilities"]["library_id"] = "synthetic-demo"
            details = {}
            for position, activity in enumerate(wire["activities"]):
                path = f"/api/activities/{activity['id']}"
                points = 140 if position < RECENT else 40
                bundle = {
                    "detail": get(path),
                    "charts": get(f"{path}/charts", max_points=points),
                    "training": get(f"{path}/training"),
                    "context": get(f"{path}/context"),
                    "lap_stats": get(f"{path}/lap-stats"),
                    "power": get(f"{path}/power"),
                    "pace": get(f"{path}/pace"),
                }
                # Only fields the app reads.
                kept = "id analysis laps source_format source_summary display_sport"
                kept += " automatic_title name_overridden garmin terrain"
                bundle["detail"] = {k: bundle["detail"][k] for k in kept.split()}
                bundle["charts"].pop("metadata_revision")
                bundle["training"].pop("input", None)
                if bundle["power"]["result"] and not bundle["power"]["result"]["curve"]:
                    bundle["power"]["result"] = {
                        "curve": [],
                        "zones": [],
                        "warnings": bundle["power"]["result"]["warnings"],
                    }
                for other in (bundle["context"]["route"] or {}).get("activities", []):
                    other["analysis"]["efforts"] = []
                    metrics = other["analysis"]["metrics"]
                    other["analysis"]["metrics"] = {
                        k: metrics[k] for k in ("distance_m", "moving_time_s")
                    }
                details[activity["id"]] = bundle

            overall = get("/api/home", tz=TIMEZONE, as_of=today)
            sports = [s["sport"] for s in overall["sports"]]
            home = {"as_of": today, "timezone": TIMEZONE, "home": {}, "progress": {}}
            for sport in [None, *sports]:
                query = {"tz": TIMEZONE, "as_of": today} | ({"sport": sport} if sport else {})
                home["home"][sport or "all"] = get("/api/home", **query)
                home["progress"][sport or "all"] = {
                    span: get("/api/progress", range=span, **query) for span in RANGES
                }

            answers = {
                "/api/coach": get("/api/coach"),
                "/api/log": get("/api/log", today=today),
                "/api/discovery": get("/api/discovery"),
                "/api/insights": get("/api/insights", tz=TIMEZONE, as_of=today),
                "/api/garmin/coverage": get("/api/garmin/coverage") | {"last_attempt": None},
                "/api/pace/predictions": get("/api/pace/predictions", as_of=today, tz=TIMEZONE),
                "/api/power/ftp": get("/api/power/ftp", tz=TIMEZONE),
            }
            for span in ("28d", "1mo", "3mo", "1yr", "3yr", "all"):
                answers[f"/api/garmin/trends?span={span}"] = get(
                    "/api/garmin/trends", end=today, span=span
                )
            for sport in [None, *sports]:
                # The whole history; the transport hands out the requested days.
                query = {"sport": sport} if sport else {}
                suffix = f"?sport={sport}" if sport else ""
                answers[f"/api/training/series{suffix}"] = get(
                    "/api/training/series", end=today, **query
                )
            starts = [AS_OF - timedelta(days=27), *(months_back(AS_OF, n) for n in (1, 3, 12, 36))]
            for start in [None, *starts]:
                query = {"start": str(start)} if start else {}
                suffix = f"?start={start}" if start else ""
                answers[f"/api/power/curve{suffix}"] = get(
                    "/api/power/curve", end=today, tz=TIMEZONE, **query
                )
            for year in sorted({int(a["start"][:4]) for a in wire["activities"]}):
                calendar = get("/api/training/calendar", year=year, tz=TIMEZONE)
                answers[f"/api/training/calendar?year={year}"] = calendar | {"sports": []}
                for month in range(1, 13):
                    log = get("/api/training/log", year=year, month=month, tz=TIMEZONE)
                    # No per-sport copies of every month are bundled, so offer no sport filter.
                    answers[f"/api/training/log?month={month}&year={year}"] = log | {"sports": []}
            shown = [(s["id"], False) for s in wire["segments"]]
            shown += [(s["id"], True) for s in answers["/api/discovery"]["suggestions"]]
            for segment, suggested in shown:
                path = f"/api/segment-results/{segment}"
                answers[path] = get(path, suggested=suggested)
                for effort in answers[path]["efforts"]:
                    profile = get(f"{path}/efforts/{effort['id']}", suggested=suggested)
                    profile["points"] = thin(profile["points"], 24)
                    answers[f"{path}/efforts/{effort['id']}"] = profile
                answers[path]["points"] = thin(answers[path]["points"], 80)
            found = answers["/api/discovery"]
            for item in found["routes"] + found["suggestions"]:
                item["points"] = thin(item["points"], 80)
            found["routes"].sort(key=lambda r: (-len(r["activity_ids"]), r["id"]))

    files = {
        "demo-library": wire,
        "demo-details": details,
        "demo-home": home,
        "demo-responses": answers,
    }
    for position, entry in enumerate(answers["/api/log"]["entries"]):
        entry["id"] = f"demo-log-{position}"
    # Segment IDs and creation times are the only random or clock-based values left.
    text = json.dumps(files)
    for segment in wire["segments"]:
        text = text.replace(
            segment["id"], str(uuid5(NAMESPACE_URL, "skrita-demo:" + segment["name"]))
        )
        text = text.replace(segment["created_at"], FETCHED_AT)
    return compact(json.loads(text))


def thin(points: list, limit: int) -> list:
    if len(points) <= limit:
        return points
    return [points[round(i * (len(points) - 1) / (limit - 1))] for i in range(limit)]


def main():
    ios = Path(__file__).resolve().parents[1] / "mobile/ios"
    for name, body in contracts().items():
        path = ios / "Tests/SkritaCoreTests/Resources" / f"{name}.json"
        path.write_text(json.dumps(body, indent=2, sort_keys=True) + "\n")
    for name, rows in demo_files().items():
        path = ios / "Sources/SkritaCore/Resources" / f"{name}.json"
        write_rows(path, rows)
        print(f"{path.name}: {path.stat().st_size / 1000:.0f} kB")


if __name__ == "__main__":
    main()
