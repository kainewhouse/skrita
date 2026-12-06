# Not Strava

A private activity library with a working ingestion and analysis foundation. The application runs locally, retains original recordings, and calculates reproducible statistics without Strava.

**Current status:** FIT/GPX/TCX import, background processing, route grouping, personal segment matching, records, API, minimal browser interface, and backup/restore work. **Automatic Garmin Connect synchronization is not connected yet.** No user credentials or recordings have been used. Route and segment algorithms have synthetic coverage but still need validation with representative real recordings.

The **native iPhone app** is in [mobile/ios](mobile/ios/README.md), with typed API access, a fictional demo, offline snapshots, Keychain credentials, and provisional activity/record/segment views. See [docs/MOBILE.md](docs/MOBILE.md) for architecture and physical-phone connection requirements. A simulator build is available; a user's phone, signing account, and remote HTTPS endpoint have not been configured.

For the next agent, start with [PROGRESS.md](PROGRESS.md). Product intent is in [SPEC.md](SPEC.md); implemented behavior is documented here and in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) and [docs/ALGORITHMS.md](docs/ALGORITHMS.md).

## Run the existing installation

From the repository root:

```sh
# Existing fictional demo: three rides on the same route and one segment.
.venv/bin/not-strava --data-dir data/demo serve
```

Open **http://127.0.0.1:8765**. This command includes a background worker; keep it running for imports to process. Stop with Ctrl+C. Closing the browser does not stop the worker. A sleeping Mac cannot process files until it wakes.

For a separate, empty personal library:

```sh
.venv/bin/not-strava --data-dir data/personal serve
```

Use **Import activities** to select FIT, GPX, or TCX files. The original is archived before a worker decodes it. Alternatively, copy completed files into `data/personal/inbox/`; the worker checks every 30 seconds. Write incoming files with a `.part` extension and rename only when complete. ZIP/FIT.gz archives must be unpacked separately.

## Install from scratch

Python 3.12–3.14 is supported by the package configuration; this installation was tested on Python 3.13. Avoid the machine's default Python 3.15 for now.

```sh
python3.13 -m venv .venv
.venv/bin/python -m pip install -r requirements.lock
.venv/bin/python -m pip install -e '.[dev]'
.venv/bin/not-strava --data-dir data/personal init
```

`requirements.lock` pins the dependency versions used for this implementation, including test tools. It is a pip-compatible version lock, not a hash-verified artifact lock. `pyproject.toml` declares compatible ranges. Runtime dependencies include FastAPI, Pydantic, the official Garmin FIT SDK, defusedxml, HTTPX, and Uvicorn.

## Command line

The `--data-dir` option precedes the command. Its default is `$NOT_STRAVA_DATA_DIR` or `./data`, relative to the current working directory. Always use an explicit directory when switching between the demo and personal library.

```sh
# Batch import; directories are scanned recursively. Decodes and analyzes by default.
.venv/bin/not-strava --data-dir data/personal import /path/to/exports

# Queue only, then process in a separate worker.
.venv/bin/not-strava --data-dir data/personal import /path/to/activity.fit --no-process
.venv/bin/not-strava --data-dir data/personal worker --once
.venv/bin/not-strava --data-dir data/personal worker

# Use this server mode when a separate worker is already running.
.venv/bin/not-strava --data-dir data/personal serve --no-worker

.venv/bin/not-strava --data-dir data/personal status
.venv/bin/not-strava --data-dir data/personal doctor
.venv/bin/not-strava --data-dir data/personal rebuild
.venv/bin/not-strava --data-dir data/personal reparse --all
.venv/bin/not-strava --data-dir data/personal reparse --import-hash HASH --no-process
.venv/bin/not-strava --data-dir data/personal metadata ACTIVITY_ID
.venv/bin/not-strava --data-dir data/personal metadata ACTIVITY_ID --expected-revision 0 --sport running
.venv/bin/not-strava --data-dir data/personal metadata ACTIVITY_ID --expected-revision 1 --clear-sport
.venv/bin/not-strava --data-dir data/personal history ACTIVITY_ID
.venv/bin/not-strava --data-dir data/personal export activities.ndjson

# Backup destination must be new and outside the library directory.
.venv/bin/not-strava --data-dir data/personal backup backups/first-snapshot
.venv/bin/not-strava verify-backup backups/first-snapshot

# Restore destination must NOT already exist. Never overwrite a working library.
.venv/bin/not-strava --data-dir data/restored restore backups/first-snapshot

# Generate demo data only in a new/empty library.
.venv/bin/not-strava --data-dir data/new-demo demo
```

Originals, current and historically referenced canonical streams, and library metadata are included in snapshots, including soft-deleted activities and failed imports. The inbox, unreferenced temporary/orphan files, and credentials are not included. Export produces one source canonical activity plus effective metadata, overrides, current analysis and input provenance per NDJSON line; it is an interchange format, not a complete backup.

`rebuild` recalculates from the current canonical streams. `reparse` explicitly decodes archived originals with the installed parser and records successful decode history. Changed session counts or multi-session boundaries require explicit mapping and fail safely, retaining prior results. Metadata edits require the revision returned by `metadata`; null/clear restores the decoded source value. Edits preserve originals, invalidate old results immediately, and queue recalculation.

## What is implemented

- Content hashes and stable IDs prevent identical files from creating duplicate activities, including files arriving through different sources.
- FIT decoding verifies CRC and splits multiple sessions. GPX/TCX preserve available location, time, sensor values, laps, and track breaks. FIT timer events and device totals are retained.
- Statistics distinguish elapsed/timer time, source/derived distance, missing/zero sensors, and duration-weighted averages. Coverage, method names, and calculation versions accompany results.
- Distance best efforts and measured-power duration efforts feed personal records separated by sport. Exclusions and deletion tombstones affect rankings without altering originals.
- Audited name/sport overrides are separate from decoded recordings. Revision checks prevent lost edits and stale worker results; clearing an override restores the current source value.
- Full routes use directed ordered path alignment. Segments use endpoint crossings and full-path checks, support repeated laps, include pauses in elapsed time, and store timing uncertainty.
- Segment definition changes create new versions and backfill imported history. Old versions remain in the database.
- SQLite jobs support atomic claims, leases, heartbeat, bounded retries, explicit failures, and reprocessing. Provider sync checkpoints advance only after originals/jobs are durable.
- Local browser views expose activities, track outlines, records, routes, segments, imports, and jobs. UI layout and detailed charts are deliberately provisional.

## API

Open `/docs` for generated OpenAPI documentation. API requests never need a third-party map service. The minimal UI uses a local SVG track outline.

All writes require `X-Not-Strava-Client: local`, and browser writes must originate from the same host/port. The default server binds to loopback. Optional private token-file authentication protects API reads/writes/downloads and documentation; non-loopback CLI binding additionally requires TLS and an explicit allowed hostname. The native client supports token authentication; the provisional browser UI has no token-login interface. No remote endpoint was deployed. See [docs/MOBILE.md](docs/MOBILE.md) before configuring phone access.

Example file import:

```sh
curl -X POST 'http://127.0.0.1:8765/api/imports?filename=activity.fit' \
  -H 'X-Not-Strava-Client: local' \
  -H 'Content-Type: application/octet-stream' \
  --data-binary @activity.fit
```

Useful reads: `/api/status`, `/api/activities`, `/api/activities/{id}`, `/api/activities/{id}/stream`, `/api/records`, `/api/routes`, `/api/segments`, `/api/segments/{id}/efforts`, `/api/summary?timezone=America/Denver`, `/api/jobs`, `/api/imports`.

Client capabilities and library identity: `/api/capabilities`. Metadata: `GET/PATCH /api/activities/{id}/metadata` (PATCH requires `expected_revision`; absent fields stay unchanged, null clears). History: `/api/activities/{id}/history`. Reparse one original: `POST /api/imports/{hash}/reparse`. Available override categories: `/api/sports`.

Creating a segment uses a name, activity ID, and zero-based inclusive start/end sample indices. Stream pagination returns the offset and total count. The browser displays at most the first 10,000 samples; API pagination exposes the rest. Segment creation from visual track selection is future work.

## Verification

```sh
.venv/bin/pytest -q
.venv/bin/ruff check src tests scripts
.venv/bin/ruff format --check src tests scripts
node --check src/not_strava/static/app.js
.venv/bin/python scripts/benchmark.py
```

Tests generate fictional recordings, including actual FIT binary files using Garmin's encoder. They do not need network access, a Garmin account, or personal data. Coverage includes numerical semantics, malformed files, matching adversaries, database/job concurrency, backup round trips, source checkpoint replay, HTTP boundaries, and end-to-end processing. The currently installed Starlette emits a test-client deprecation warning for HTTPX; requests/tests still pass. The CI configuration is supplied for future use; it has not run on a remote service.

## Next milestones

1. Verify Garmin Personal API access, official discovery/download/pagination schemas, and account-specific limits; implement the adapter and OS credential storage. See [docs/GARMIN.md](docs/GARMIN.md).
2. Import representative recordings supplied by the user; compare device values and label repeated routes/segments. Measure false matches before relying on segment PRs.
3. Validate the iPhone app against an authenticated HTTPS endpoint and a physical device; add background upload/cache lifecycle tests and improve connection setup.
4. Add source-revision review, explicit parser session mapping, fuzzy duplicate review, and better sparse-GPS diagnostics.
5. Add requested statistics, zones, moving-time policy, splits, elevation filtering, graphs, and UI after sports/devices and preferences are known.

No Strava subscription should be canceled based solely on this prototype. The live automatic-import and real-recording validation gates in the specification remain open.
