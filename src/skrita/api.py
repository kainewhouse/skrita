import json
import secrets
from datetime import date
from importlib.resources import files
from typing import Literal
from urllib.parse import urlsplit
from zoneinfo import ZoneInfoNotFoundError

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from skrita import __version__
from skrita import export as track_export
from skrita.activity_context import activity_context
from skrita.activity_preview import activity_preview
from skrita.activity_search import MAX_QUERY_LENGTH, SearchFilters, automatic_title
from skrita.activity_stats import chart_stream
from skrita.coach import CoachService
from skrita.config import Settings
from skrita.discovery import DiscoveryScan
from skrita.discovery import results as discovery_results
from skrita.garmin_changes import KINDS, ChangeStore
from skrita.garmin_context import activity_source
from skrita.garmin_trends import garmin_trends
from skrita.home import RANGES, HomeService
from skrita.insights import InsightsService
from skrita.jobs import Queue
from skrita.lap_stats import lap_stats
from skrita.library import Library
from skrita.metadata import SPORTS, ConflictError, MetadataPatch, effective_activity
from skrita.pace import WINDOW_DAYS, PaceSettingsInput
from skrita.photo_store import PhotoStore
from skrita.photos import DERIVATIVE_LIMITS, MAX_ORIGINAL_BYTES
from skrita.power import PowerSettingsInput
from skrita.segment_editor import segment_geometry
from skrita.segment_results import segment_results
from skrita.session_log import AboutInput, EntryInput, SessionLog
from skrita.terrain import terrain_legs
from skrita.training import TrainingSettingsInput
from skrita.training_log import TrainingLogService


class SegmentInput(BaseModel):
    activity_id: str
    expected_stream_hash: str | None = None
    expected_sport: str | None = None
    start_index: int = Field(ge=0)
    end_index: int = Field(ge=1)
    name: str = Field(min_length=1, max_length=200)


class ExclusionInput(BaseModel):
    excluded: bool


class ChangeDecision(BaseModel):
    action: Literal["accept", "ignore"]


class PhotoOrderInput(BaseModel):
    photo_ids: list[str] = Field(max_length=200)


async def read_body(request: Request, limit: int, message: str) -> bytes:
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > limit:
            raise HTTPException(413, message)
        data.extend(chunk)
    return bytes(data)


def create_app(
    settings: Settings | None = None, garmin_sync=None, coach: CoachService | None = None
) -> FastAPI:
    """``garmin_sync`` is the server's running GarminSync, if any; it enables Sync now.
    ``coach`` turns on written notes, which send a health summary to an AI service."""
    library = Library(settings or Settings.from_env())
    app = FastAPI(
        title="Skrita",
        version=__version__,
        description="Private activity pipeline. Run a separate worker to process imports.",
    )
    app.state.library = library
    changes = ChangeStore(library)
    discovery = DiscoveryScan(library.settings.data_dir)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=list(library.settings.allowed_hosts))

    @app.middleware("http")
    async def local_boundary(request: Request, call_next):
        token = library.settings.access_token
        if token and (
            request.url.path.startswith("/api/")
            or request.url.path in {"/docs", "/redoc", "/openapi.json"}
        ):
            supplied = request.headers.get("authorization", "")
            if not secrets.compare_digest(supplied.encode(), ("Bearer " + token).encode()):
                return JSONResponse(
                    {"detail": "Access token required"},
                    status_code=401,
                    headers={"WWW-Authenticate": "Bearer", "Cache-Control": "no-store"},
                )
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            origin = request.headers.get("origin")
            if origin and urlsplit(origin).netloc != request.headers.get("host"):
                return JSONResponse({"detail": "Cross-origin writes are disabled"}, status_code=403)
            if request.headers.get("x-skrita-client") != "local":
                return JSONResponse(
                    {"detail": "Writes require X-Skrita-Client: local"}, status_code=403
                )
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        if request.url.path == "/":
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data: blob:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
            )
        return response

    @app.exception_handler(KeyError)
    async def not_found(request, exc):
        return JSONResponse({"detail": "Resource not found"}, status_code=404)

    @app.exception_handler(ValueError)
    async def invalid(request, exc):
        return JSONResponse({"detail": str(exc)}, status_code=422)

    @app.exception_handler(ConflictError)
    async def conflict(request, exc):
        return JSONResponse({"detail": str(exc)}, status_code=409)

    @app.get("/")
    def index():
        return FileResponse(files("skrita").joinpath("static/index.html"))

    @app.get("/static/{name}")
    def static(name: str):
        if name not in {"app.js", "style.css"}:
            raise HTTPException(404)
        return FileResponse(files("skrita").joinpath("static", name))

    @app.get("/api/status")
    def status():
        with library.db.connect() as c:
            jobs = {
                r["status"]: r["count"]
                for r in c.execute("SELECT status,count(*) AS count FROM jobs GROUP BY status")
            }
            total = c.execute(
                "SELECT count(*) FROM activities WHERE deleted_at IS NULL"
            ).fetchone()[0]
            pending = c.execute(
                "SELECT count(*) FROM activities WHERE deleted_at IS NULL AND analysis_json IS NULL"
            ).fetchone()[0]
            sync = [dict(r) for r in c.execute("SELECT * FROM sync_state")]
        return {
            "version": __version__,
            "activities": total,
            "pending_analysis": pending,
            "jobs": jobs,
            "garmin": garmin_state(sync),
            "sync": sync,
            "worker": "Run skrita worker separately",
        }

    def garmin_state(sync: list[dict]) -> dict:
        row = next((r for r in sync if r["provider"] == "garmin"), None)
        if not row or not row.get("enabled"):
            return {"state": "not_connected", "open_changes": changes.open_count()}
        expires = row.get("key_expires_on")
        days_left = (date.fromisoformat(expires) - date.today()).days if expires else None
        return {
            "key_expires_on": expires,
            "key_days_left": days_left,
            "state": "error" if row.get("last_error") else "connected",
            "newest_activity_start": row.get("cursor"),
            "last_attempt": row.get("last_attempt"),
            "last_success": row.get("last_success"),
            "last_error": row.get("last_error"),
            "open_changes": changes.open_count(),
        }

    @app.get("/api/capabilities")
    def capabilities():
        with library.db.connect() as c:
            identity = c.execute("SELECT id FROM library_identity WHERE singleton=1").fetchone()[0]
        return {
            "api_version": 1,
            "app_version": __version__,
            "library_id": identity,
            "authentication_required": library.settings.access_token is not None,
            "features": [
                "activities",
                "records",
                "segments",
                "segment_editor",
                "segment_results",
                "route_discovery",
                "file_import",
                "metadata_overrides",
                "display_names",
                "decode_history",
                "hr_zone_load",
                "training_trends",
                "activity_export",
                "activity_stats",
                "activity_charts",
                "activity_context",
                "activity_preview",
                "activity_lap_stats",
                "activity_search",
                "home_cards",
                "training_log",
                "activity_photos",
                "power_analysis",
                "pace_analysis",
                "garmin_changes",
                "garmin_context",
                "garmin_trends",
                "insights",
                "session_log",
                *(["garmin_sync_now"] if garmin_sync is not None else []),
                *(["coach"] if coach is not None else []),
            ],
            "supported_formats": ["fit", "gpx", "tcx"],
            "export_formats": [*track_export.FORMATS, "original"],
            "garmin_sync": True,
        }

    @app.post("/api/imports", status_code=202)
    async def submit(request: Request, filename: str = Query(min_length=1, max_length=255)):
        data = bytearray()
        async for chunk in request.stream():
            if len(data) + len(chunk) > library.settings.max_file_bytes:
                raise HTTPException(413, "File exceeds configured size limit")
            data.extend(chunk)
        # Archive writes run outside the event loop.
        from starlette.concurrency import run_in_threadpool

        return await run_in_threadpool(library.submit, bytes(data), filename)

    @app.get("/api/imports")
    def imports(limit: int = Query(100, ge=1, le=1000)):
        with library.db.connect() as c:
            return [
                dict(r)
                for r in c.execute(
                    "SELECT hash,format,byte_count,created_at,status,error FROM imports ORDER BY created_at DESC LIMIT ?",
                    (limit,),
                )
            ]

    @app.get("/api/activities")
    def activities(
        limit: int = Query(100, ge=1, le=1000),
        offset: int = Query(0, ge=0),
        sport: str | None = None,
    ):
        return library.list_activities(limit, offset, sport or None)

    @app.get("/api/activities/search")
    def search_activities(
        q: str | None = Query(None, max_length=MAX_QUERY_LENGTH),
        sport: str | None = None,
        start_from: date | None = None,
        start_to: date | None = None,
        timezone: str = "UTC",
        limit: int = Query(50, ge=1, le=200),
        cursor: str | None = Query(None, max_length=512),
    ):
        filters = SearchFilters(q or None, sport or None, start_from, start_to, timezone)
        return library.search_activities(filters, limit, cursor or None)

    @app.get("/api/sports")
    def sports():
        return {"categories": SPORTS}

    @app.get("/api/training/settings")
    def training_settings():
        return library.training.settings()

    @app.put("/api/training/settings")
    def update_training_settings(body: TrainingSettingsInput):
        return library.training.update_settings(body)

    @app.get("/api/training/settings/history")
    def training_history():
        return library.training.history()

    @app.get("/api/activities/{id_}/training")
    def activity_training(id_: str):
        return library.training.activity_result(id_)

    @app.get("/api/training/series")
    def training_series(end: date, start: date | None = None, sport: str | None = None):
        return library.training.series(start, end, sport or None)

    @app.get("/api/power/settings")
    def power_settings():
        return library.power.settings()

    @app.put("/api/power/settings")
    def update_power_settings(body: PowerSettingsInput):
        return library.power.update_settings(body)

    @app.get("/api/power/settings/history")
    def power_settings_history():
        return library.power.history()

    @app.get("/api/activities/{id_}/power")
    def activity_power(id_: str):
        return library.power.activity_result(id_)

    @app.get("/api/power/curve")
    def power_curve(
        sport: str | None = Query(None, max_length=64),
        start: date | None = None,
        end: date | None = None,
        tz: str | None = Query(None, max_length=64),
    ):
        try:
            return library.power.curve(sport or None, start, end, tz or None)
        except ZoneInfoNotFoundError:
            raise HTTPException(422, "Unknown reporting timezone") from None

    @app.get("/api/pace/settings")
    def pace_settings():
        return library.pace.settings()

    @app.put("/api/pace/settings")
    def update_pace_settings(body: PaceSettingsInput):
        return library.pace.update_settings(body)

    @app.get("/api/activities/{id_}/pace")
    def activity_pace(id_: str):
        return library.pace.activity_result(id_)

    @app.get("/api/pace/predictions")
    def pace_predictions(
        as_of: date | None = None,
        days: int = Query(WINDOW_DAYS, ge=7, le=730),
        tz: str | None = Query(None, max_length=64),
    ):
        try:
            return library.pace.predictions(as_of, days, tz or None)
        except ZoneInfoNotFoundError:
            raise HTTPException(422, "Unknown reporting timezone") from None

    @app.get("/api/power/ftp")
    def ftp_history(
        sport: str | None = Query(None, max_length=64), tz: str | None = Query(None, max_length=64)
    ):
        try:
            return library.power.ftp_history(sport or None, tz or None)
        except ZoneInfoNotFoundError:
            raise HTTPException(422, "Unknown reporting timezone") from None

    training_log_service = TrainingLogService(library)

    @app.get("/api/training/log")
    def training_log(
        year: int = Query(..., ge=2, le=9998),
        month: int = Query(..., ge=1, le=12),
        tz: str | None = None,
        sport: str | None = None,
        limit: int = Query(40, ge=1, le=100),
    ):
        try:
            return training_log_service.log(year, month, tz or None, sport or None, limit)
        except ZoneInfoNotFoundError:
            raise HTTPException(422, "Unknown reporting timezone") from None

    @app.get("/api/training/calendar")
    def training_calendar(
        year: int = Query(..., ge=2, le=9998),
        tz: str | None = None,
        sport: str | None = None,
    ):
        try:
            return training_log_service.calendar(year, tz or None, sport or None)
        except ZoneInfoNotFoundError:
            raise HTTPException(422, "Unknown reporting timezone") from None

    @app.get("/api/activities/{id_}/metadata")
    def metadata(id_: str):
        return library.metadata(id_)

    @app.patch("/api/activities/{id_}/metadata")
    def edit_metadata(id_: str, body: MetadataPatch):
        return library.update_metadata(id_, body)

    @app.get("/api/activities/{id_}/history")
    def history(id_: str):
        return library.history(id_)

    @app.get("/api/activities/{id_}")
    def activity(id_: str):
        row, canonical = library.activity(id_)
        display, device = activity_source(library.db, row, canonical)
        terrain = None
        if (display or row["sport"]) in {
            "backcountry_skiing",
            "trail_running",
            "hiking",
            "mountaineering",
            "mountain_biking",
            "cross_country_skiing",
            "skate_skiing",
            "snowshoeing",
        }:
            terrain = terrain_legs(canonical)
        return {
            "display_sport": display,
            "automatic_title": automatic_title(canonical.source_format, display or row["sport"]),
            "name_overridden": row["name_override"] is not None,
            "garmin": device,
            "terrain": terrain,
            "id": id_,
            "name": row["name"],
            "sport": row["sport"],
            "start": row["start"],
            "end": row["end"],
            "sample_count": len(canonical.samples),
            "source_format": canonical.source_format,
            "parser_version": canonical.parser_version,
            "metadata_revision": row["edit_revision"],
            "source_metadata": {"name": canonical.name, "sport": canonical.sport},
            "overrides": {"name": row["name_override"], "sport": row["sport_override"]},
            "analysis_input": json.loads(row["analysis_input_json"] or "null"),
            "source_summary": canonical.source_summary,
            "analysis": json.loads(row["analysis_json"] or "null"),
            "laps": canonical.laps,
            "timer_intervals": canonical.timer_intervals,
            "warnings": canonical.warnings,
        }

    @app.get("/api/activities/{id_}/stream")
    def stream(id_: str, offset: int = Query(0, ge=0), limit: int = Query(5000, ge=1, le=10000)):
        _, canonical = library.activity(id_)
        return {
            "offset": offset,
            "total": len(canonical.samples),
            "samples": canonical.samples[offset : offset + limit],
        }

    @app.get("/api/activities/{id_}/context")
    def context(id_: str, limit: int = Query(50, ge=1, le=200)):
        return activity_context(library.db, id_, limit)

    @app.get("/api/activities/{id_}/preview")
    def preview(id_: str, max_points: int = Query(256, ge=2, le=512)):
        row, canonical = library.activity(id_)
        return {
            **activity_preview(id_, canonical.samples, max_points),
            "stream_hash": row["stream_hash"],
            "metadata_revision": row["metadata_revision"],
        }

    @app.get("/api/activities/{id_}/lap-stats")
    def lap_statistics(id_: str):
        row, canonical = library.activity(id_)
        return {
            **lap_stats(effective_activity(canonical, row)),
            "activity_id": id_,
            "stream_hash": row["stream_hash"],
            "metadata_revision": row["metadata_revision"],
        }

    @app.get("/api/activities/{id_}/charts")
    def charts(
        id_: str,
        axis: str = Query("distance", pattern="^(distance|time)$"),
        max_points: int = Query(2000, ge=2, le=2000),
    ):
        row, canonical = library.activity(id_)
        result = chart_stream(effective_activity(canonical, row), axis, max_points)
        return {
            **result,
            "stream_hash": row["stream_hash"],
            "metadata_revision": row["metadata_revision"],
        }

    def original_file(id_: str, named: bool = False):
        row, canonical = library.activity(id_)
        with library.db.connect() as c:
            imported = c.execute(
                "SELECT * FROM imports WHERE hash=?", (row["import_hash"],)
            ).fetchone()
        path = library.archive.resolve(imported["original_path"])
        if not named:
            return FileResponse(
                path, filename=f"{id_}.{imported['format']}", media_type="application/octet-stream"
            )
        header = track_export.content_disposition(canonical.name, row["start"], imported["format"])
        return FileResponse(
            path, media_type="application/octet-stream", headers={"Content-Disposition": header}
        )

    @app.get("/api/activities/{id_}/original")
    def original(id_: str):
        return original_file(id_)

    @app.get("/api/activities/{id_}/export/{fmt}")
    def export_track(id_: str, fmt: str):
        if fmt == "original":
            return original_file(id_, named=True)
        if fmt not in track_export.FORMATS:
            raise HTTPException(404, "Unknown export format")
        row, canonical = library.activity(id_)
        effective = effective_activity(canonical, row)
        try:
            body = track_export.export_activity(effective, fmt)
        except track_export.ExportUnavailable as exc:
            raise HTTPException(409, str(exc)) from exc
        media_type, extension = track_export.FORMATS[fmt]
        return Response(
            body,
            media_type=media_type,
            headers={
                "Content-Disposition": track_export.content_disposition(
                    canonical.name, row["start"], extension
                )
            },
        )

    @app.get("/api/activities/{id_}/export")
    def export(id_: str):
        _, canonical = library.activity(id_)
        return canonical

    @app.delete("/api/activities/{id_}")
    def delete(id_: str):
        if not library.delete_activity(id_):
            raise HTTPException(404)
        return {"deleted": True, "original_retained": True}

    # Activity photos (docs/ARCHITECTURE.md § Activity photos). Bodies are raw bytes.
    photos = PhotoStore(library)

    def image_response(data: bytes, media_type: str, disposition: str) -> Response:
        return Response(
            data,
            media_type=media_type,
            headers={
                "Content-Disposition": disposition,
                "Content-Security-Policy": "default-src 'none'; sandbox",
            },
        )

    @app.get("/api/activities/{id_}/photos")
    def list_photos(id_: str):
        return photos.photos(id_)

    @app.post("/api/activities/{id_}/photos")
    async def add_photo(
        id_: str, request: Request, captured_at: str | None = Query(None, max_length=64)
    ):
        from starlette.concurrency import run_in_threadpool

        data = await read_body(request, MAX_ORIGINAL_BYTES, "Photo exceeds the 25 MiB limit")
        photo, created = await run_in_threadpool(photos.add, id_, data, captured_at)
        return JSONResponse(photo, status_code=201 if created else 200)

    @app.put("/api/activities/{id_}/photos/order")
    def reorder_photos(id_: str, body: PhotoOrderInput):
        return photos.reorder(id_, body.photo_ids)

    @app.put("/api/activities/{id_}/photos/{photo_id}/{variant}")
    async def put_photo_derivative(id_: str, photo_id: str, variant: str, request: Request):
        from starlette.concurrency import run_in_threadpool

        if variant not in DERIVATIVE_LIMITS:
            raise HTTPException(404, "Unknown photo variant")
        limit = DERIVATIVE_LIMITS[variant][0]
        data = await read_body(request, limit, f"The {variant} image exceeds {limit} bytes")
        return await run_in_threadpool(photos.put_derivative, id_, photo_id, variant, data)

    @app.get("/api/activities/{id_}/photos/{photo_id}/{variant}")
    def photo_file(id_: str, photo_id: str, variant: str):
        if variant not in {"display", "thumbnail", "original"}:
            raise HTTPException(404, "Unknown photo variant")
        data, media_type, extension = photos.read(id_, photo_id, variant)
        if variant == "original":
            disposition = f'attachment; filename="photo-{photo_id}{extension}"'
        else:
            disposition = f'inline; filename="photo-{photo_id}-{variant}.jpg"'
        return image_response(data, media_type, disposition)

    @app.post("/api/activities/{id_}/photos/{photo_id}/cover")
    def cover_photo(id_: str, photo_id: str):
        return photos.set_cover(id_, photo_id)

    @app.delete("/api/activities/{id_}/photos/{photo_id}")
    def delete_photo(id_: str, photo_id: str):
        removed = photos.delete(id_, photo_id)
        return {"deleted": True, "blobs_removed": removed}

    @app.get("/api/summary")
    def summary(timezone: str = "UTC", sport: str | None = None):
        try:
            return library.summary(timezone, sport or None)
        except ZoneInfoNotFoundError:
            raise HTTPException(422, "Unknown reporting timezone") from None

    home_service = HomeService(library)

    @app.get("/api/home")
    def home(
        tz: str | None = Query(None, max_length=64),
        sport: str | None = Query(None, max_length=64),
        as_of: date | None = None,
    ):
        try:
            return home_service.home(tz or None, sport or None, as_of)
        except ZoneInfoNotFoundError:
            raise HTTPException(422, "Unknown reporting timezone") from None

    @app.get("/api/insights")
    def insights(tz: str | None = Query(None, max_length=64), as_of: date | None = None):
        try:
            return InsightsService(library).insights(tz or None, as_of)
        except ZoneInfoNotFoundError:
            raise HTTPException(422, "Unknown reporting timezone") from None

    # Written by the owner; separate from recorded activities.
    log = SessionLog(library.db)

    @app.get("/api/log")
    def session_log(today: date):
        return log.state(today)

    @app.post("/api/log", status_code=201)
    def add_to_log(entry: EntryInput):
        return {"id": log.add(entry)}

    @app.put("/api/log/about")
    def write_about(body: AboutInput):
        log.set_about(body.text)
        return {"about": log.about()}

    @app.delete("/api/log/{id_}")
    def delete_from_log(id_: str):
        if not log.delete(id_):
            raise HTTPException(404)
        return {"deleted": True}

    if coach is not None:

        @app.get("/api/coach")
        def coach_note():
            return coach.state()

        @app.post("/api/coach", status_code=202)
        def write_coach_note(
            tz: str | None = Query(None, max_length=64),
            as_of: date | None = None,
            units: Literal["metric", "imperial"] | None = None,
        ):
            try:
                coach.start(tz or None, as_of, units)
            except ZoneInfoNotFoundError:
                raise HTTPException(422, "Unknown reporting timezone") from None
            return coach.state()

    @app.get("/api/progress")
    def progress(
        range_: str = Query("1M", alias="range", pattern="^(" + "|".join(RANGES) + ")$"),
        tz: str | None = Query(None, max_length=64),
        sport: str | None = Query(None, max_length=64),
        as_of: date | None = None,
    ):
        try:
            return home_service.progress(range_, tz or None, sport or None, as_of)
        except ZoneInfoNotFoundError:
            raise HTTPException(422, "Unknown reporting timezone") from None

    @app.post("/api/activities/{id_}/restore")
    def restore(id_: str):
        if not library.restore_activity(id_):
            raise HTTPException(404, "Deleted activity not found")
        return {"restored": True}

    @app.get("/api/records")
    def records(sport: str | None = None):
        return library.records(sport or None)

    @app.get("/api/activities/{id_}/segment-geometry")
    def editor_geometry(
        id_: str,
        start_index: int | None = None,
        end_index: int | None = None,
        max_points: int = Query(2000, ge=2, le=2000),
    ):
        return segment_geometry(library, id_, start_index, end_index, max_points)

    @app.get("/api/discovery")
    def discover():
        return discovery_results(library) | {
            "scanning": discovery.running,
            "scan_failed": discovery.failed,
        }

    @app.post("/api/discovery/scan", status_code=202)
    def scan_history():
        discovery.start()
        return {"accepted": True}

    @app.get("/api/routes")
    def routes():
        with library.db.connect() as c:
            return [
                dict(r)
                for r in c.execute("""SELECT r.id,r.name,r.sport,r.distance_m,r.method_version,count(*) AS activity_count
                FROM routes r JOIN route_members m ON m.route_id=r.id JOIN activities a ON a.id=m.activity_id
                WHERE a.deleted_at IS NULL GROUP BY r.id ORDER BY activity_count DESC,r.id""")
            ]

    @app.get("/api/routes/{id_}/activities")
    def route_activities(id_: str):
        with library.db.connect() as c:
            return [
                dict(r)
                for r in c.execute(
                    """SELECT a.id,a.name,a.start,a.sport,a.analysis_json FROM route_members m
                JOIN activities a ON a.id=m.activity_id WHERE m.route_id=? AND a.deleted_at IS NULL ORDER BY a.start""",
                    (id_,),
                )
            ]

    @app.get("/api/segment-results/{id_}")
    def personal_results(id_: str, suggested: bool = False):
        return segment_results(library, id_, suggested)

    @app.get("/api/segment-results/{id_}/efforts/{effort_id}")
    def effort_profile(id_: str, effort_id: str, suggested: bool = False):
        return segment_results(library, id_, suggested, effort_id)

    @app.get("/api/segments")
    def segments():
        with library.db.connect() as c:
            return [
                dict(r)
                for r in c.execute("""SELECT s.*,v.distance_m,v.id AS version_id FROM segments s
                JOIN segment_versions v ON v.segment_id=s.id AND v.version=s.current_version ORDER BY s.created_at""")
            ]

    @app.post("/api/segments", status_code=201)
    def segment(body: SegmentInput):
        return library.create_segment(
            body.activity_id,
            body.start_index,
            body.end_index,
            body.name,
            expected_stream_hash=body.expected_stream_hash,
            expected_sport=body.expected_sport,
        )

    @app.put("/api/segments/{id_}")
    def revise_segment(id_: str, body: SegmentInput):
        return library.create_segment(
            body.activity_id, body.start_index, body.end_index, body.name, id_
        )

    @app.get("/api/segments/{id_}/efforts")
    def segment_efforts(id_: str):
        with library.db.connect() as c:
            return [
                dict(r)
                for r in c.execute(
                    """SELECT e.*,a.name AS activity_name FROM segment_efforts e
                JOIN segment_versions v ON v.id=e.segment_version_id JOIN segments s ON s.id=v.segment_id
                JOIN activities a ON a.id=e.activity_id WHERE s.id=? AND v.version=s.current_version
                AND a.deleted_at IS NULL ORDER BY e.eligible DESC,e.excluded,e.elapsed_s,e.start""",
                    (id_,),
                )
            ]

    @app.patch("/api/efforts/{kind}/{id_}")
    def exclude(kind: str, id_: str, body: ExclusionInput):
        if not library.set_excluded(kind, id_, body.excluded):
            raise HTTPException(404)
        return {"excluded": body.excluded}

    @app.get("/api/jobs")
    def jobs(limit: int = Query(100, ge=1, le=1000)):
        with library.db.connect() as c:
            return [
                dict(r)
                for r in c.execute(
                    "SELECT id,kind,status,attempts,max_attempts,error,created_at,updated_at FROM jobs ORDER BY updated_at DESC LIMIT ?",
                    (limit,),
                )
            ]

    @app.post("/api/jobs/{id_}/retry")
    def retry(id_: str):
        if not Queue(library.db).retry(id_):
            raise HTTPException(409, "Only failed jobs can be retried")
        return {"queued": True}

    @app.post("/api/garmin/sync", status_code=202)
    def garmin_sync_now():
        if garmin_sync is None:
            raise HTTPException(409, "Garmin sync is not running in this server")
        if not garmin_sync.enabled():
            raise HTTPException(409, "Garmin is not connected for this library")
        garmin_sync.request()
        return {"requested": True}

    @app.get("/api/garmin/trends")
    def garmin_trend_window(
        end: date, span: Literal["28d", "1mo", "3mo", "1yr", "3yr", "all"] = "28d"
    ):
        if not 8 <= end.year <= 9998:
            raise ValueError("Choose a supported calendar year")
        return garmin_trends(library.db, end, span)

    @app.get("/api/garmin/coverage")
    def garmin_coverage():
        with library.db.connect() as c:
            c.execute("BEGIN")
            current = c.execute(
                """SELECT count(*) AS imports, count(g.payload) AS details FROM sources s
                LEFT JOIN garmin_data g ON g.key=s.external_id AND g.dataset='activity' AND g.status=200
                WHERE s.provider='garmin' AND EXISTS (SELECT 1 FROM activities a
                WHERE a.import_hash=s.import_hash AND a.deleted_at IS NULL)"""
            ).fetchone()
            archive = c.execute(
                """SELECT count(DISTINCT dataset) AS datasets,
                count(CASE WHEN status>=400 THEN 1 END) AS errors,
                max(fetched_at) AS last_attempt FROM garmin_data"""
            ).fetchone()
        return dict(current) | dict(archive) | {"open_changes": changes.open_count()}

    @app.get("/api/garmin/changes")
    def garmin_changes():
        return changes.open_changes()

    @app.post("/api/garmin/changes/{external_id}/{kind}")
    def garmin_change_decision(external_id: str, kind: str, body: ChangeDecision):
        if kind not in KINDS:
            raise HTTPException(422, "Unknown kind of change")
        return changes.resolve(external_id, kind, body.action)

    @app.post("/api/rebuild", status_code=202)
    def rebuild():
        return {"queued": library.rebuild()}

    @app.post("/api/imports/{hash_}/reparse", status_code=202)
    def reparse(hash_: str):
        return {"queued": library.reparse(hash_)}

    return app
