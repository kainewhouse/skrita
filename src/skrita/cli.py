import argparse
import json
import logging
import sys
import threading
from dataclasses import replace
from datetime import date
from pathlib import Path

from skrita.backup import backup_library, restore_library, verify_backup
from skrita.coach import PROVIDERS, CoachError, CoachService
from skrita.config import Settings
from skrita.insights import InsightsService
from skrita.library import Library
from skrita.metadata import SPORTS, MetadataPatch
from skrita.pace import WINDOW_DAYS, PaceSettingsInput, ThresholdPace
from skrita.power import FtpProfile, PowerSettingsInput
from skrita.training import TrainingSettingsInput
from skrita.worker import Worker

COACH_HELP = (
    "Write a coaching note each morning. Sends a summary of your training, sleep and heart "
    "readings to an AI service through Claude Code, Codex or OpenCode"
)


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(
        prog="skrita", description="Private activity library and processing worker"
    )
    root.add_argument(
        "--data-dir", type=Path, help="Library location (default: SKRITA_DATA_DIR or ./data)"
    )
    commands = root.add_subparsers(dest="command", required=True)
    commands.add_parser("init", help="Create the library and apply database migrations")
    commands.add_parser("discover", help="Scan local history for repeated directed segments")
    ingest = commands.add_parser(
        "import", help="Import files or directories of FIT/GPX/TCX recordings"
    )
    ingest.add_argument("paths", type=Path, nargs="+")
    ingest.add_argument("--no-process", action="store_true")
    worker = commands.add_parser("worker", help="Watch the inbox and process durable jobs")
    worker.add_argument(
        "--once", action="store_true", help="Scan once and drain currently available work"
    )
    worker.add_argument("--no-garmin", action="store_true", help="Do not poll Garmin")
    serve = commands.add_parser("serve", help="Run the private web app and a background worker")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8765)
    serve.add_argument("--no-worker", action="store_true")
    serve.add_argument("--no-garmin", action="store_true", help="Do not poll Garmin")
    serve.add_argument("--coach", action="store_true", help=COACH_HELP)
    serve.add_argument("--access-token-file", type=Path)
    serve.add_argument(
        "--allow-host",
        action="append",
        default=[],
        help="Exact HTTP hostname accepted from a phone/proxy",
    )
    serve.add_argument("--tls-cert", type=Path)
    serve.add_argument("--tls-key", type=Path)
    token = commands.add_parser(
        "create-access-token", help="Create a private personal-server token file (never printed)"
    )
    token.add_argument("destination", type=Path)
    garmin = commands.add_parser(
        "garmin", help="Automatic Garmin Connect sync (key read from macOS Keychain)"
    )
    garmin.add_argument(
        "action",
        choices=[
            "connect",
            "sync",
            "status",
            "disconnect",
            "key-expiry",
            "compare",
            "archive",
            "data",
            "changes",
        ],
    )
    garmin.add_argument(
        "--accept", metavar="ID", help="With changes: accept this Garmin activity ID"
    )
    garmin.add_argument(
        "--ignore", metavar="ID", help="With changes: ignore this Garmin activity ID"
    )
    garmin.add_argument(
        "--kind",
        choices=["deleted", "sport", "edited"],
        help="With changes --accept/--ignore: which change",
    )
    garmin.add_argument(
        "--limit", type=int, default=30, help="With archive: most requests to make now"
    )
    garmin.add_argument("--dataset", help="With data: which stored Garmin data set to print")
    garmin.add_argument(
        "--key", default="-", help="With data: day, window start or activity ID (default: '-')"
    )
    garmin.add_argument(
        "--expires-on", type=date.fromisoformat, help="With key-expiry: the key's expiry date"
    )
    garmin.add_argument("--full", action="store_true", help="Rescan all history, not just new")
    garmin.add_argument(
        "--retry-failed", action="store_true", help="Retry activities that failed to download"
    )
    garmin.add_argument("--no-process", action="store_true", help="Download only; skip decoding")
    service = commands.add_parser(
        "service", help="Run this library's server at login (macOS LaunchAgent)"
    )
    service.add_argument("action", choices=["install", "uninstall", "status"])
    service.add_argument("--port", type=int, default=8766)
    service.add_argument("--coach", action="store_true", help=COACH_HELP)
    service.add_argument("--access-token-file", type=Path)
    service.add_argument(
        "--allow-host",
        action="append",
        default=[],
        help="Extra hostname, e.g. this Mac's Tailscale name (requires --access-token-file)",
    )
    commands.add_parser("status", help="Show counts and outstanding jobs")
    commands.add_parser("doctor", help="Verify database integrity and original/canonical checksums")
    commands.add_parser("demo", help="Seed an EMPTY library with three fictional rides")
    commands.add_parser("rebuild", help="Recalculate derived data from canonical streams")
    reparse = commands.add_parser(
        "reparse", help="Re-decode archived originals with the installed parser"
    )
    selection = reparse.add_mutually_exclusive_group(required=True)
    selection.add_argument("--all", action="store_true")
    selection.add_argument("--import-hash")
    reparse.add_argument("--no-process", action="store_true")
    metadata = commands.add_parser("metadata", help="Inspect or edit reversible activity metadata")
    metadata.add_argument("activity_id")
    metadata.add_argument("--expected-revision", type=int)
    names = metadata.add_mutually_exclusive_group()
    names.add_argument("--name")
    names.add_argument("--clear-name", action="store_true")
    sports = metadata.add_mutually_exclusive_group()
    sports.add_argument("--sport", choices=SPORTS)
    sports.add_argument("--clear-sport", action="store_true")
    metadata.add_argument("--no-process", action="store_true")
    history = commands.add_parser(
        "history", help="Inspect canonical decode and metadata edit history"
    )
    history.add_argument("activity_id")
    training = commands.add_parser(
        "training-settings", help="Inspect or replace dated heart-rate settings (JSON input)"
    )
    training.add_argument(
        "--file", type=Path, help="JSON with expected_revision and plan; personal values stay local"
    )
    training.add_argument("--no-process", action="store_true")
    power = commands.add_parser(
        "power-settings", help="Inspect dated FTP settings, add one FTP, or replace them (JSON)"
    )
    power_input = power.add_mutually_exclusive_group()
    power_input.add_argument(
        "--file", type=Path, help="JSON with expected_revision and plan; personal values stay local"
    )
    power_input.add_argument("--ftp", type=float, help="Your known FTP in watts")
    power.add_argument("--from", dest="effective_from", type=date.fromisoformat)
    power.add_argument("--group", choices=("cycling", "running"), default="cycling")
    physiology = commands.add_parser(
        "physiology", help="FTP and heart-rate profiles from your Garmin data; saves with --apply"
    )
    physiology.add_argument("--apply", action="store_true", help="Save them as your settings")
    physiology.add_argument("--max-hr", type=float, help="Your maximum heart rate (required once)")
    automatic = physiology.add_mutually_exclusive_group()
    automatic.add_argument(
        "--auto", action="store_true", help="With --apply: also add later changes after each sync"
    )
    automatic.add_argument("--no-auto", action="store_true", help="With --apply: stop doing so")
    physiology.add_argument("--no-process", action="store_true")
    pace = commands.add_parser(
        "pace-settings",
        help="Inspect threshold pace settings, add one pace, or replace them (JSON)",
    )
    pace_input = pace.add_mutually_exclusive_group()
    pace_input.add_argument("file", nargs="?", type=Path)
    pace_input.add_argument(
        "--threshold", type=float, help="Your one-hour race pace in seconds per km"
    )
    pace.add_argument("--from", dest="effective_from", type=date.fromisoformat)
    predictions = commands.add_parser(
        "race-predictions", help="Race times supported by recent runs, as JSON"
    )
    predictions.add_argument("--as-of", type=date.fromisoformat)
    predictions.add_argument("--days", type=int, default=WINDOW_DAYS)
    curve = commands.add_parser("power-curve", help="Export the library power curve as JSON")
    curve.add_argument("--sport")
    curve.add_argument("--start", type=date.fromisoformat)
    curve.add_argument("--end", type=date.fromisoformat)
    series = commands.add_parser(
        "training-series", help="Export daily load and training trends as JSON"
    )
    series.add_argument("--start", required=True, type=date.fromisoformat)
    series.add_argument("--end", required=True, type=date.fromisoformat)
    series.add_argument("--sport")
    insights = commands.add_parser(
        "insights", help="Print today's guidance and the numbers behind it as JSON"
    )
    insights.add_argument("--as-of", type=date.fromisoformat)
    coach = commands.add_parser(
        "coach", help="Send a health summary to an AI model and print its note (see --preview)"
    )
    coach.add_argument("--as-of", type=date.fromisoformat)
    coach.add_argument("--units", choices=["metric", "imperial"])
    coach.add_argument(
        "--provider", choices=[p.id for p in PROVIDERS], help="Use only this one, without fallback"
    )
    coach.add_argument(
        "--preview", action="store_true", help="Print what would be sent, and send nothing"
    )
    backup = commands.add_parser("backup", help="Create a consistent portable snapshot")
    backup.add_argument("destination", type=Path)
    restore = commands.add_parser("restore", help="Restore into a new --data-dir")
    restore.add_argument("source", type=Path)
    verify = commands.add_parser(
        "verify-backup", help="Check snapshot checksums and database integrity"
    )
    verify.add_argument("source", type=Path)
    export = commands.add_parser(
        "export", help="Export active canonical activities and analysis as NDJSON"
    )
    export.add_argument("destination", type=Path)
    return root


def _start_garmin(library: Library, stop: threading.Event, sync=None) -> threading.Thread:
    """Poll Garmin in the background. Each pass checks that this library is
    connected, so `skrita garmin connect` takes effect without a restart."""
    from skrita.sync import GarminSync

    sync = sync or GarminSync(library)
    thread = threading.Thread(target=sync.run_forever, args=(stop,), daemon=True)
    thread.start()
    return thread


def execute(args) -> dict | None:
    settings = Settings(args.data_dir.resolve()) if args.data_dir else Settings.from_env()
    if args.command == "discover":
        from skrita.discovery import scan

        return scan(settings.data_dir)
    if args.command == "create-access-token":
        from skrita.access import create_access_token

        create_access_token(args.destination)
        return {"created": str(args.destination), "permissions": "0600", "token_printed": False}
    if args.command == "restore":
        return restore_library(args.source, settings.data_dir)
    if args.command == "verify-backup":
        manifest = verify_backup(args.source)
        return {"verified": True, "files": len(manifest["files"])}
    if args.command == "service":
        from skrita import service

        if args.action == "install":
            return service.install(
                settings.data_dir,
                args.port,
                args.access_token_file,
                tuple(args.allow_host),
                args.coach,
            )
        if args.action == "uninstall":
            return service.uninstall()
        return service.status()
    library = Library(settings)
    worker = Worker(library)
    if args.command == "init":
        return {"data_dir": str(settings.data_dir), "initialized": True}
    if args.command == "import":
        submitted, failed = [], []
        for supplied in args.paths:
            paths = (
                sorted(
                    p
                    for p in supplied.rglob("*")
                    if p.is_file() and p.suffix.lower() in {".fit", ".gpx", ".tcx"}
                )
                if supplied.is_dir()
                else [supplied]
            )
            for path in paths:
                try:
                    submitted.append(library.submit_file(path))
                except (ValueError, OSError) as exc:
                    failed.append({"file": path.name, "error": str(exc)})
        if not args.no_process:
            worker.drain()
        with library.db.connect() as c:
            processing_failed = c.execute(
                "SELECT count(*) FROM jobs WHERE status='failed'"
            ).fetchone()[0]
        return {
            "submitted": submitted,
            "submission_errors": failed,
            "failed_jobs_in_library": processing_failed,
        }
    if args.command == "garmin":
        from skrita.sync import GarminSync, _safe_error

        sync = GarminSync(library)
        if args.action == "connect":
            return sync.connect()
        if args.action == "disconnect":
            return sync.disconnect()
        if args.action == "status":
            return sync.status()
        if args.action == "key-expiry":
            return sync.set_key_expiry(args.expires_on)
        if args.action == "compare":
            from skrita.validation import compare_garmin

            return compare_garmin(library)
        if args.action == "changes":
            if args.accept and args.ignore:
                raise ValueError("Use either --accept or --ignore")
            chosen = args.accept or args.ignore
            if not chosen:
                return {"open_changes": sync.changes.open_changes()}
            if not args.kind:
                raise ValueError("Say which change with --kind deleted, sport or edited")
            return sync.changes.resolve(chosen, args.kind, "accept" if args.accept else "ignore")
        if args.action == "data":
            if args.dataset is None:
                return sync.archive.status()
            return sync.archive.get(args.dataset, args.key)
        if args.action == "archive":
            if not sync.enabled():
                raise ValueError("Garmin sync is not connected for this library")
            return sync.sync_archive(args.limit)
        result = sync.run(full=args.full, retry_failed=args.retry_failed)
        if args.full:
            try:
                result["changes"] = sync.check_changes()
            except Exception as exc:  # a report only; the activity sync already succeeded
                result["changes"] = {"error": _safe_error(exc)}
        if not args.no_process:
            result["jobs_processed"] = worker.drain()
        return result
    if args.command == "worker":
        if args.once:
            return {"inbox": worker.scan_inbox(), "jobs_processed": worker.drain()}
        stop = threading.Event()
        garmin_thread = _start_garmin(library, stop) if not args.no_garmin else None
        try:
            worker.run(stop)
        finally:
            stop.set()
            if garmin_thread:
                garmin_thread.join(timeout=5)
    elif args.command == "serve":
        import uvicorn

        from skrita.access import read_access_token
        from skrita.api import create_app

        if bool(args.tls_cert) != bool(args.tls_key):
            raise ValueError("Supply both --tls-cert and --tls-key")
        if any(not host or any(ch in host for ch in "*/:@") for host in args.allow_host):
            raise ValueError(
                "Allowed hosts must be exact hostnames without a scheme, port, or wildcard"
            )
        token = read_access_token(args.access_token_file) if args.access_token_file else None
        if args.host not in {"127.0.0.1", "localhost", "::1"} and not (
            token and args.tls_cert and args.tls_key and args.allow_host
        ):
            raise ValueError(
                "Non-loopback binding requires a private access token, TLS certificate/key, and explicit --allow-host"
            )
        if args.allow_host and token is None:
            raise ValueError("Additional hosts require an access token")
        settings = replace(
            settings,
            access_token=token,
            allowed_hosts=settings.allowed_hosts + tuple(args.allow_host),
        )

        stop = threading.Event()
        background = None
        garmin_thread = garmin_sync = coach = None
        if args.coach:
            coach = CoachService(library)
            threading.Thread(target=coach.run_forever, args=(stop,), daemon=True).start()
        if not args.no_worker:
            background = threading.Thread(target=worker.run, args=(stop,), daemon=True)
            background.start()
            if not args.no_garmin:
                from skrita.sync import GarminSync

                garmin_sync = GarminSync(library)
                garmin_thread = _start_garmin(library, stop, garmin_sync)
        try:
            uvicorn.run(
                create_app(settings, garmin_sync, coach),
                host=args.host,
                port=args.port,
                access_log=False,
                ssl_certfile=str(args.tls_cert) if args.tls_cert else None,
                ssl_keyfile=str(args.tls_key) if args.tls_key else None,
            )
        finally:
            stop.set()
            if background:
                background.join(timeout=5)
            if garmin_thread:
                garmin_thread.join(timeout=5)
    elif args.command == "status":
        with library.db.connect() as c:
            return {
                "activities": c.execute(
                    "SELECT count(*) FROM activities WHERE deleted_at IS NULL"
                ).fetchone()[0],
                "jobs": [
                    dict(r)
                    for r in c.execute("SELECT status,count(*) AS count FROM jobs GROUP BY status")
                ],
                "failures": [
                    dict(r)
                    for r in c.execute("SELECT id,kind,error FROM jobs WHERE status='failed'")
                ],
                "garmin": "see `skrita garmin status`",
            }
    elif args.command == "demo":
        from skrita.demo import seed

        return seed(library)
    elif args.command == "doctor":
        from skrita.diagnostics import inspect_library

        return inspect_library(library)
    elif args.command == "rebuild":
        queued = library.rebuild()
        return {"queued": queued, "processed": worker.drain()}
    elif args.command == "reparse":
        queued = library.reparse(args.import_hash)
        processed = 0 if args.no_process else worker.drain()
        with library.db.connect() as c:
            failures = c.execute("SELECT count(*) FROM jobs WHERE status='failed'").fetchone()[0]
        return {"queued": queued, "processed": processed, "failed_jobs_in_library": failures}
    elif args.command == "metadata":
        changes = {}
        if args.name is not None or args.clear_name:
            changes["name"] = args.name
        if args.sport is not None or args.clear_sport:
            changes["sport"] = args.sport
        if not changes:
            return library.metadata(args.activity_id)
        if args.expected_revision is None:
            raise ValueError("Inspect metadata first, then pass --expected-revision to edit")
        result = library.update_metadata(
            args.activity_id, MetadataPatch(expected_revision=args.expected_revision, **changes)
        )
        if not args.no_process:
            worker.drain()
        return result
    elif args.command == "history":
        return library.history(args.activity_id)
    elif args.command == "training-settings":
        if args.file is None:
            return library.training.settings()
        body = TrainingSettingsInput.model_validate_json(args.file.read_text())
        result = library.training.update_settings(body)
        if not args.no_process:
            worker.drain()
        return result
    elif args.command == "power-settings":
        if args.file is not None:
            return library.power.update_settings(
                PowerSettingsInput.model_validate_json(args.file.read_text())
            )
        if args.ftp is None:
            return library.power.settings()
        if args.effective_from is None:
            raise ValueError("Pass --from YYYY-MM-DD, the day this FTP took effect")
        return library.power.set_ftp(
            FtpProfile(effective_from=args.effective_from, group=args.group, ftp_w=args.ftp)
        )
    elif args.command == "pace-settings":
        if args.file is not None:
            return library.pace.update_settings(
                PaceSettingsInput.model_validate_json(args.file.read_text())
            )
        if args.threshold is None:
            return library.pace.settings()
        if args.effective_from is None:
            raise ValueError("Pass --from YYYY-MM-DD, the day this pace took effect")
        return library.pace.set_threshold(
            ThresholdPace(effective_from=args.effective_from, threshold_s_per_km=args.threshold)
        )
    elif args.command == "race-predictions":
        return library.pace.predictions(args.as_of, args.days)
    elif args.command == "physiology":
        if not args.apply:
            return library.physiology.suggestion(args.max_hr)
        auto = True if args.auto else False if args.no_auto else None
        result = library.physiology.apply(args.max_hr, auto)
        if not args.no_process:
            worker.drain()
        return result
    elif args.command == "power-curve":
        return library.power.curve(args.sport, args.start, args.end)
    elif args.command == "training-series":
        return library.training.series(args.start, args.end, args.sport)
    elif args.command == "insights":
        return InsightsService(library).insights(as_of=args.as_of)
    elif args.command == "coach":
        chosen = tuple(p for p in PROVIDERS if args.provider in {None, p.id})
        coach = CoachService(library, chosen)
        prepared = coach.prepare(None, args.as_of, args.units)
        if args.preview:
            print(prepared[0])
            return None
        try:
            return coach.generate(prepared)
        except CoachError as error:
            raise ValueError(f"No model could write a note: {error}") from None
    elif args.command == "backup":
        return backup_library(library, args.destination)
    elif args.command == "export":
        count = 0
        with library.db.connect() as c:
            rows = c.execute(
                "SELECT id,analysis_json FROM activities WHERE deleted_at IS NULL ORDER BY start,id"
            ).fetchall()
        with args.destination.open("x", encoding="utf-8") as output:
            for row in rows:
                current, activity = library.activity(row["id"])
                output.write(
                    json.dumps(
                        {
                            "id": row["id"],
                            "activity": activity.model_dump(mode="json"),
                            "metadata": {
                                "revision": current["edit_revision"],
                                "name": current["name"],
                                "sport": current["sport"],
                                "overrides": {
                                    "name": current["name_override"],
                                    "sport": current["sport_override"],
                                },
                            },
                            "analysis": json.loads(current["analysis_json"] or "null"),
                            "analysis_input": json.loads(current["analysis_input_json"] or "null"),
                        }
                    )
                    + "\n"
                )
                count += 1
        return {"exported": count, "destination": str(args.destination)}
    return None


def main():
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)  # one line per request is noise
    try:
        result = execute(parser().parse_args())
        if result is not None:
            print(json.dumps(result, indent=2))
            if (
                result.get("submission_errors")
                or result.get("failed_jobs_in_library")
                or result.get("ok") is False
            ):
                sys.exit(1)
    except KeyboardInterrupt:
        pass
    except (ValueError, OSError, KeyError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
