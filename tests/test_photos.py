"""Activity photos: byte checks, storage, API, privacy and backup. Synthetic bytes only."""

import struct

import pytest
from conftest import gpx_bytes, track
from fastapi.testclient import TestClient

from skrita.api import create_app
from skrita.backup import backup_library, restore_library, verify_backup
from skrita.config import Settings
from skrita.diagnostics import inspect_library
from skrita.library import Library
from skrita.photo_store import PhotoStore, photo_id
from skrita.photos import PhotoError, sniff, validate_derivative
from skrita.storage import digest
from skrita.worker import Worker

WRITE = {"X-Skrita-Client": "local"}


def segment(marker: int, payload: bytes) -> bytes:
    return bytes([0xFF, marker]) + struct.pack(">H", len(payload) + 2) + payload


def jpeg(width=64, height=48, extra=(), scan=b"\x12\x34\xff\x00\x56\xff\xd0\x78", trailer=b""):
    """A structurally valid (not decodable) synthetic JPEG with chosen segments."""
    jfif = segment(0xE0, b"JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00")
    dqt = segment(0xDB, b"\x00" + bytes(range(64)))
    sof = segment(0xC0, b"\x08" + struct.pack(">HH", height, width) + b"\x01\x01\x11\x00")
    dht = segment(0xC4, b"\x00" + bytes(16) + b"")
    sos = segment(0xDA, b"\x01\x01\x00\x00\x3f\x00")
    return (
        b"\xff\xd8" + jfif + b"".join(extra) + dqt + sof + dht + sos + scan + b"\xff\xd9" + trailer
    )


def exif_gps_segment() -> bytes:
    """APP1 Exif with a GPS IFD pointer (tag 0x8825) — what derivatives must never carry."""
    tiff = (
        b"MM\x00\x2a\x00\x00\x00\x08"
        + b"\x00\x01"
        + b"\x88\x25\x00\x04\x00\x00\x00\x01\x00\x00\x00\x1a"
        + b"\x00\x00\x00\x00"
    )
    gps = b"\x00\x01" + b"\x00\x02\x00\x05\x00\x00\x00\x03\x00\x00\x00\x00" + b"\x00\x00\x00\x00"
    return segment(0xE1, b"Exif\x00\x00" + tiff + gps)


def png(width=10, height=7) -> bytes:
    ihdr = struct.pack(">II", width, height) + b"\x08\x02\x00\x00\x00"
    return b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + ihdr + b"\x00" * 4


def heic() -> bytes:
    return struct.pack(">I", 24) + b"ftypheic" + b"\x00\x00\x00\x00" + b"mif1heic" + b"\x00" * 16


def original_with_gps() -> bytes:
    """A synthetic 'camera original' whose EXIF carries a GPS IFD; stored byte-for-byte."""
    return jpeg(4032, 3024, extra=[exif_gps_segment()])


@pytest.fixture
def client(tmp_path):
    settings = Settings(tmp_path / "library")
    app = create_app(settings)
    library: Library = app.state.library
    library.submit(gpx_bytes(), "ride.gpx")
    Worker(library).drain()
    with TestClient(app) as test_client:
        test_client.activity_id = test_client.get("/api/activities").json()[0]["id"]
        test_client.library = library
        yield test_client


# Pure checks


def test_sniff_accepts_only_supported_magic_bytes():
    assert sniff(jpeg(640, 480)).media_type == "image/jpeg"
    assert (sniff(jpeg(640, 480)).width, sniff(jpeg(640, 480)).height) == (640, 480)
    assert (sniff(png()).media_type, sniff(png()).width, sniff(png()).height) == (
        "image/png",
        10,
        7,
    )
    assert sniff(heic()).media_type == "image/heic"
    for bad in (b"GIF89a....", b"<svg/>", b"\x00" * 20, b"", b"RIFF\x00\x00\x00\x00WEBPVP8 "):
        with pytest.raises(PhotoError):
            sniff(bad)
    # The original's EXIF is never interpreted; only the frame size is read.
    assert sniff(original_with_gps()).width == 4032


def test_derivative_validation_rejects_metadata_and_oversize():
    assert validate_derivative(jpeg(2048, 1536), "display") == (2048, 1536)
    assert validate_derivative(jpeg(400, 300), "thumbnail") == (400, 300)
    icc = segment(0xE2, b"ICC_PROFILE\x00\x01\x01" + b"\x00" * 32)
    adobe = segment(0xEE, b"Adobe\x00\x64\x00\x00\x00\x00\x01")
    assert validate_derivative(jpeg(100, 100, extra=[icc, adobe]), "thumbnail") == (100, 100)
    rejected = [
        jpeg(100, 100, extra=[exif_gps_segment()]),
        jpeg(100, 100, extra=[segment(0xE1, b"http://ns.adobe.com/xap/1.0/\x00<x:xmpmeta/>")]),
        jpeg(100, 100, extra=[segment(0xED, b"Photoshop 3.0\x00")]),
        jpeg(100, 100, extra=[segment(0xFE, b"comment")]),
        jpeg(100, 100, extra=[segment(0xE2, b"MPF\x00\x00\x00")]),
        jpeg(100, 100, extra=[segment(0xE5, b"maker")]),
        jpeg(100, 100, trailer=b"Exif\x00\x00appended"),
        jpeg(2049, 10),
        png(),
        b"\xff\xd8\xff\xe0\x00\x10JFIF",
    ]
    for data in rejected:
        with pytest.raises(PhotoError):
            validate_derivative(data, "display")
    with pytest.raises(PhotoError):
        validate_derivative(jpeg(513, 10), "thumbnail")
    with pytest.raises(PhotoError):
        validate_derivative(jpeg(100, 100, scan=b"\x00" * (1024 * 1024)), "thumbnail")


# API


def upload(client, data, **params):
    return client.post(
        f"/api/activities/{client.activity_id}/photos", content=data, params=params, headers=WRITE
    )


def test_upload_list_fetch_and_privacy(client):
    caps = client.get("/api/capabilities").json()["features"]
    assert "activity_photos" in caps
    original = original_with_gps()
    response = upload(client, original, captured_at="2026-01-01T05:30:00-07:00")
    assert response.status_code == 201
    photo = response.json()
    assert photo["id"] == photo_id(client.activity_id, digest(original))
    assert photo["captured_at"] == "2026-01-01T12:30:00+00:00"
    assert photo["cover"] is True and photo["display"] is None and photo["thumbnail"] is None
    assert photo["original"]["sha256"] == digest(original)
    # Retrying the same bytes after a dropped response is idempotent.
    again = upload(client, original)
    assert again.status_code == 200 and again.json()["id"] == photo["id"]

    base = f"/api/activities/{client.activity_id}/photos/{photo['id']}"
    assert client.get(base + "/display").status_code == 404
    display, thumb = jpeg(2048, 1536), jpeg(400, 300)
    assert client.put(base + "/display", content=display, headers=WRITE).status_code == 200
    put = client.put(base + "/thumbnail", content=thumb, headers=WRITE)
    assert put.status_code == 200 and put.json()["thumbnail"]["width"] == 400
    assert put.json()["width"] == 2048 and put.json()["height"] == 1536

    listing = client.get(f"/api/activities/{client.activity_id}/photos").json()
    assert [p["id"] for p in listing["photos"]] == [photo["id"]]
    assert listing["limits"]["original_bytes"] == 25 * 1024 * 1024
    # List responses never carry the original's metadata.
    assert b"Exif" not in client.get(f"/api/activities/{client.activity_id}/photos").content
    assert "gps" not in client.get(f"/api/activities/{client.activity_id}/photos").text.lower()

    served = client.get(base + "/display")
    assert served.status_code == 200 and served.content == display
    assert served.headers["content-type"] == "image/jpeg"
    assert served.headers["content-disposition"].startswith("inline")
    assert b"Exif" not in served.content and b"Exif" not in client.get(base + "/thumbnail").content
    raw = client.get(base + "/original")
    assert raw.content == original  # byte-for-byte, only through this explicit route
    assert raw.headers["content-disposition"].startswith("attachment")

    items = client.get("/api/activities").json()
    assert items[0]["photo_count"] == 1 and items[0]["cover_photo_id"] == photo["id"]
    search = client.get("/api/activities/search").json()["items"][0]
    assert search["photo_count"] == 1 and search["cover_photo_id"] == photo["id"]


def test_rejects_unsafe_or_invalid_uploads(client):
    assert upload(client, b"GIF89a" + b"\x00" * 20).status_code == 422
    assert upload(client, jpeg(), captured_at="2026-01-01T05:30:00").status_code == 422
    assert upload(client, jpeg(), captured_at="yesterday").status_code == 422
    big = jpeg(scan=b"\x00" * (25 * 1024 * 1024))
    assert upload(client, big).status_code == 413
    photo = upload(client, heic()).json()
    base = f"/api/activities/{client.activity_id}/photos/{photo['id']}"
    gps = jpeg(800, 600, extra=[exif_gps_segment()])
    response = client.put(base + "/display", content=gps, headers=WRITE)
    assert response.status_code == 422 and "EXIF" in response.json()["detail"]
    assert client.put(base + "/thumbnail", content=jpeg(1000, 10), headers=WRITE).status_code == 422
    assert client.put(base + "/poster", content=jpeg(), headers=WRITE).status_code == 404
    assert client.put(base + "/display", content=jpeg(), headers={}).status_code == 403
    assert client.get("/api/activities/missing/photos").status_code == 404
    assert client.get(base.replace(photo["id"], "nope") + "/display").status_code == 404


def test_order_cover_delete_and_blob_cleanup(client):
    shared_thumb = jpeg(300, 300)
    ids = []
    for width in (100, 200, 300):
        photo = upload(client, jpeg(width, 50)).json()
        base = f"/api/activities/{client.activity_id}/photos/{photo['id']}"
        client.put(base + "/thumbnail", content=shared_thumb, headers=WRITE)
        ids.append(photo["id"])
    path = f"/api/activities/{client.activity_id}/photos"
    assert [p["position"] for p in client.get(path).json()["photos"]] == [0, 1, 2]
    reordered = client.put(path + "/order", json={"photo_ids": ids[::-1]}, headers=WRITE).json()
    assert [p["id"] for p in reordered["photos"]] == ids[::-1]
    assert reordered["photos"][0]["cover"] is True
    bad = client.put(path + "/order", json={"photo_ids": ids[:2]}, headers=WRITE)
    assert bad.status_code == 422
    cover = client.post(f"{path}/{ids[1]}/cover", headers=WRITE).json()
    assert [p["id"] for p in cover["photos"]] == [ids[1], ids[2], ids[0]]

    library = client.library
    thumb_file = library.settings.data_dir / f"photos/{digest(shared_thumb)[:2]}"
    thumb_file = thumb_file / f"{digest(shared_thumb)}.jpg"
    assert thumb_file.exists() and oct(thumb_file.stat().st_mode & 0o777) == "0o600"
    first = client.delete(f"{path}/{ids[0]}", headers=WRITE).json()
    assert first == {"deleted": True, "blobs_removed": 1}  # its original; thumbnail is shared
    assert thumb_file.exists()
    client.delete(f"{path}/{ids[1]}", headers=WRITE)
    last = client.delete(f"{path}/{ids[2]}", headers=WRITE).json()
    assert last["blobs_removed"] == 2 and not thumb_file.exists()
    assert client.get(path).json()["photos"] == []
    assert client.get("/api/activities").json()[0]["photo_count"] == 0
    with library.db.connect() as c:
        assert c.execute("SELECT count(*) FROM photo_blobs").fetchone()[0] == 0


def test_same_bytes_on_two_activities_share_one_blob(tmp_path):
    library = Library(Settings(tmp_path / "library"))
    library.submit(gpx_bytes(), "a.gpx")
    library.submit(gpx_bytes(track(shift_s=3600)), "b.gpx")
    Worker(library).drain()
    first, second = [row["id"] for row in library.list_activities()]
    store = PhotoStore(library)
    data = jpeg(320, 240)
    one, _ = store.add(first, data)
    two, _ = store.add(second, data)
    assert one["id"] != two["id"] and one["original"]["sha256"] == two["original"]["sha256"]
    blob = library.settings.data_dir / f"photos/{digest(data)[:2]}/{digest(data)}.jpg"
    assert store.delete(first, one["id"]) == 0 and blob.exists()
    assert store.delete(second, two["id"]) == 1 and not blob.exists()
    # A file lost after its row was written is re-created by re-uploading the same bytes.
    three, _ = store.add(first, data)
    blob.unlink()
    with pytest.raises(OSError):
        store.read(first, three["id"], "original")
    _, created = store.add(first, data)
    assert not created and store.read(first, three["id"], "original")[0] == data


def test_deleted_activity_hides_photos_until_restored(client):
    photo = upload(client, jpeg()).json()
    path = f"/api/activities/{client.activity_id}/photos"
    assert client.delete(f"/api/activities/{client.activity_id}", headers=WRITE).status_code == 200
    assert client.get(path).status_code == 404
    assert client.get(f"{path}/{photo['id']}/original").status_code == 404
    assert (
        client.post(f"/api/activities/{client.activity_id}/restore", headers=WRITE).status_code
        == 200
    )
    assert client.get(path).json()["photos"][0]["id"] == photo["id"]


def test_backup_restore_and_doctor_include_photos(client, tmp_path):
    library = client.library
    original = original_with_gps()
    photo = upload(client, original).json()
    base = f"/api/activities/{client.activity_id}/photos/{photo['id']}"
    client.put(base + "/display", content=jpeg(1024, 768), headers=WRITE)
    assert inspect_library(library)["photos_checked"] == 2
    assert inspect_library(library)["ok"]

    result = backup_library(library, tmp_path / "backup")
    manifest = verify_backup(tmp_path / "backup")
    photo_files = [name for name in manifest["files"] if name.startswith("photos/")]
    assert len(photo_files) == 2
    restore_library(tmp_path / "backup", tmp_path / "restored")
    copy = Library(Settings(tmp_path / "restored"))
    data, media_type, _ = PhotoStore(copy).read(client.activity_id, photo["id"], "original")
    assert data == original and media_type == "image/jpeg"
    assert result["files"] == len(manifest["files"])

    # A backup missing a referenced photo fails verification.
    (tmp_path / "backup" / photo_files[0]).unlink()
    with pytest.raises((ValueError, OSError)):
        verify_backup(tmp_path / "backup")

    # Corruption is reported by doctor.
    blob = library.settings.data_dir / photo_files[0]
    blob.write_bytes(b"corrupt")
    report = inspect_library(library)
    assert not report["ok"] and report["errors"][0]["kind"] == "photo"


def test_photo_routes_require_authentication_and_private_responses(tmp_path):
    token = "synthetic-photo-token-for-tests-only"
    app = create_app(Settings(tmp_path / "secured", access_token=token))
    library = app.state.library
    library.submit(gpx_bytes(), "ride.gpx")
    Worker(library).drain()
    activity = library.list_activities()[0]["id"]
    store = PhotoStore(library)
    photo, _ = store.add(activity, original_with_gps())
    store.put_derivative(activity, photo["id"], "thumbnail", jpeg())
    base = f"/api/activities/{activity}/photos"
    auth = {"Authorization": f"Bearer {token}"}
    with TestClient(app) as client:
        for path in (base, f"{base}/{photo['id']}/original", f"{base}/{photo['id']}/thumbnail"):
            assert client.get(path).status_code == 401
            assert client.get(path, headers={"Authorization": "Bearer wrong"}).status_code == 401
            response = client.get(path, headers=auth)
            assert response.status_code == 200
            assert response.headers["Cache-Control"] == "no-store"
            assert response.headers["X-Content-Type-Options"] == "nosniff"
        path = f"{base}/{photo['id']}"
        assert client.delete(path, headers=WRITE).status_code == 401
        assert client.delete(path, headers=auth).status_code == 403
        assert (
            client.delete(
                path, headers=auth | WRITE | {"Origin": "https://untrusted.example"}
            ).status_code
            == 403
        )
        assert len(store.photos(activity)["photos"]) == 1
