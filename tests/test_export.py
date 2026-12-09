import csv
import io
import json
from datetime import UTC, datetime, timedelta
from xml.etree import ElementTree as ET

import pytest
from conftest import gpx_bytes, track
from fastapi.testclient import TestClient

from skrita import export
from skrita.api import create_app
from skrita.config import Settings
from skrita.models import Activity, Lap, Sample
from skrita.parsers import parse
from skrita.worker import Worker


def rich():
    activity = track([(i * 5, i) for i in range(40)])
    for i, s in enumerate(activity.samples):
        s.altitude_m = 1600 + i / 4
        s.distance_m = i * 5.0
        s.part = 0 if i < 25 else 1
    activity.laps = [
        Lap(start=activity.samples[0].time, timer_s=20, distance_m=100),
        Lap(start=activity.samples[20].time, timer_s=19, distance_m=95),
    ]
    return activity


def assert_samples_match(original, parsed, power=True):
    assert len(parsed.samples) == len(original.samples)
    for a, b in zip(original.samples, parsed.samples, strict=True):
        assert b.time == a.time
        assert abs(b.latitude - a.latitude) < 1e-6
        assert abs(b.longitude - a.longitude) < 1e-6
        assert b.altitude_m == pytest.approx(a.altitude_m)
        assert b.heart_rate_bpm == a.heart_rate_bpm
        assert b.cadence_rpm == a.cadence_rpm
        if power:
            assert b.power_w == a.power_w


def test_gpx_round_trip_with_segments_and_namespaces():
    activity = rich()
    data = export.to_gpx(activity)
    root = ET.fromstring(data)
    assert root.tag == "{http://www.topografix.com/GPX/1/1}gpx"
    assert len(root.findall(".//{http://www.topografix.com/GPX/1/1}trkseg")) == 2
    assert b"<time>2026-01-01T12:00:00Z</time>" in data
    assert b"TrackPointExtension/v1" in data
    parsed = parse(data, "x.gpx")[0]
    assert_samples_match(activity, parsed, power=False)
    assert {s.part for s in parsed.samples} == {0, 1}
    assert parsed.name == activity.name


def test_gpx_escapes_name():
    activity = rich()
    activity.name = "A & B <c>"
    assert parse(export.to_gpx(activity), "x.gpx")[0].name == "A & B <c>"


def test_tcx_round_trip_with_laps_and_power():
    activity = rich()
    data = export.to_tcx(activity)
    root = ET.fromstring(data)
    assert root.tag.endswith("TrainingCenterDatabase")
    parsed = parse(data, "x.tcx")[0]
    assert_samples_match(activity, parsed)
    assert len(parsed.laps) == 2
    assert parsed.sport == "cycling"
    assert [s.distance_m for s in parsed.samples] == [s.distance_m for s in activity.samples]


def test_tcx_without_laps_or_gps():
    activity = Activity(
        name="Indoor",
        sport="indoor_cycling",
        source_format="test",
        parser_version="t",
        start=datetime(2026, 1, 1, tzinfo=UTC),
        samples=[
            Sample(time=datetime(2026, 1, 1, tzinfo=UTC) + timedelta(seconds=i), power_w=150)
            for i in range(5)
        ],
    )
    parsed = parse(export.to_tcx(activity), "x.tcx")[0]
    assert len(parsed.samples) == 5
    assert parsed.samples[0].latitude is None
    assert parsed.samples[0].power_w == 150
    with pytest.raises(export.ExportUnavailable):
        export.to_gpx(activity)
    with pytest.raises(export.ExportUnavailable):
        export.to_kml(activity)
    with pytest.raises(export.ExportUnavailable):
        export.to_geojson(activity)
    assert len(export.to_csv(activity).decode().splitlines()) == 6


def test_kml_and_geojson_coordinates():
    activity = rich()
    root = ET.fromstring(export.to_kml(activity))
    ns = {"k": "http://www.opengis.net/kml/2.2"}
    lines = root.findall(".//k:LineString/k:coordinates", ns)
    assert len(lines) == 2
    points = [p for line in lines for p in line.text.split()]
    assert len(points) == 40
    lon, lat, alt = map(float, points[0].split(","))
    assert abs(lat - activity.samples[0].latitude) < 1e-6
    assert alt == pytest.approx(1600)

    doc = json.loads(export.to_geojson(activity))
    assert doc["type"] == "FeatureCollection"
    feature = doc["features"][0]
    assert feature["properties"]["name"] == activity.name
    assert feature["properties"]["start"] == "2026-01-01T12:00:00Z"
    assert feature["geometry"]["type"] == "MultiLineString"
    flat = [c for seg in feature["geometry"]["coordinates"] for c in seg]
    assert flat[0][:2] == [activity.samples[0].longitude, activity.samples[0].latitude]
    assert flat[0][2] == pytest.approx(1600)
    single = json.loads(export.to_geojson(track()))["features"][0]
    assert single["geometry"]["type"] == "LineString"
    assert len(single["properties"]["coordinateProperties"]["times"]) == 301


def test_csv_header_rows_and_empty_cells():
    activity = rich()
    activity.samples[3].heart_rate_bpm = None
    rows = list(csv.reader(io.StringIO(export.to_csv(activity).decode())))
    assert rows[0] == export.CSV_COLUMNS
    assert len(rows) == 41
    assert rows[1][0] == "2026-01-01T12:00:00Z"
    assert rows[2][1] == "1.0"
    assert rows[4][6] == ""
    assert rows[1][8] == "200.0"


def test_filename_sanitizing():
    when = datetime(2026, 3, 4, 5, tzinfo=UTC)
    assert (
        export.safe_filename('../Morning "Run"; \r\n x', when, "gpx")
        == "Morning-Run-x-2026-03-04.gpx"
    )
    assert export.safe_filename("日本語", None, "csv") == "activity-undated.csv"
    header = export.content_disposition("Café ride", "2026-03-04T05:00:00+00:00", "gpx")
    assert header.startswith('attachment; filename="Cafe-ride-2026-03-04.gpx"')
    assert "filename*=UTF-8''Caf%C3%A9%20ride-2026-03-04.gpx" in header


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(Settings(tmp_path / "api"))) as client:
        yield client


def imported(client, content, name="ride.gpx"):
    client.post(
        f"/api/imports?filename={name}", content=content, headers={"X-Skrita-Client": "local"}
    )
    Worker(client.app.state.library).drain()
    return client.get("/api/activities").json()[0]["id"]


def test_api_exports(client):
    id_ = imported(client, gpx_bytes())
    assert "activity_export" in client.get("/api/capabilities").json()["features"]
    assert client.get("/api/capabilities").json()["export_formats"] == [
        "gpx", "tcx", "kml", "geojson", "csv", "original",
    ]  # fmt: skip
    expected = {
        "gpx": "application/gpx+xml",
        "tcx": "application/vnd.garmin.tcx+xml",
        "kml": "application/vnd.google-earth.kml+xml",
        "geojson": "application/geo+json",
        "csv": "text/csv; charset=utf-8",
    }
    for fmt, media in expected.items():
        response = client.get(f"/api/activities/{id_}/export/{fmt}")
        assert response.status_code == 200, fmt
        assert response.headers["content-type"] == media
        assert response.headers["content-disposition"] == (
            f'attachment; filename="Synthetic-test-course-2026-01-01.{fmt}"'
        )
    parsed = parse(client.get(f"/api/activities/{id_}/export/gpx").content, "x.gpx")[0]
    assert len(parsed.samples) == 301
    original = client.get(f"/api/activities/{id_}/export/original")
    assert original.content == gpx_bytes()
    assert original.headers["content-disposition"].endswith('2026-01-01.gpx"')
    assert client.get(f"/api/activities/{id_}/export/pdf").status_code == 404
    assert client.get("/api/activities/missing/export/gpx").status_code == 404
    assert client.get(f"/api/activities/{id_}/export").json()["schema_version"] == 1


def test_api_export_without_gps_is_409_and_uses_override_name(client):
    content = b"""<TrainingCenterDatabase xmlns="http://www.garmin.com/xmlschemas/TrainingCenterDatabase/v2"><Activities><Activity Sport="Other"><Id>2026-02-02T10:00:00Z</Id><Lap StartTime="2026-02-02T10:00:00Z"><TotalTimeSeconds>2</TotalTimeSeconds><Track><Trackpoint><Time>2026-02-02T10:00:00Z</Time></Trackpoint><Trackpoint><Time>2026-02-02T10:00:01Z</Time></Trackpoint></Track></Lap></Activity></Activities></TrainingCenterDatabase>"""
    id_ = imported(client, content, "gym.tcx")
    for fmt in ("gpx", "kml", "geojson"):
        response = client.get(f"/api/activities/{id_}/export/{fmt}")
        assert response.status_code == 409
        assert "GPS" in response.json()["detail"]
    assert client.get(f"/api/activities/{id_}/export/csv").status_code == 200
    assert client.get(f"/api/activities/{id_}/export/tcx").status_code == 200


def test_api_export_requires_token(tmp_path):
    token = "t" * 43
    app = create_app(Settings(tmp_path, access_token=token, allowed_hosts=("testserver",)))
    with TestClient(app) as client:
        assert client.get("/api/activities/x/export/gpx").status_code == 401
        headers = {"Authorization": f"Bearer {token}"}
        assert client.get("/api/activities/x/export/gpx", headers=headers).status_code == 404
