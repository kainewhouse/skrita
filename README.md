# Skrita

A private activity library with a working ingestion and analysis foundation. The application runs locally, retains original recordings, and calculates reproducible statistics without Strava.

**Current status:** FIT/GPX/TCX import, background processing, route grouping, personal segment matching, records, API, minimal browser interface, and backup/restore work. **Automatic Garmin Connect sync works** through Garmin's Personal API (see [docs/GARMIN.md](docs/GARMIN.md)). Route and segment algorithms have synthetic coverage but still need validation with representative real recordings.

The **native iPhone app** is in [mobile/ios](mobile/ios/README.md), with typed API access, a fictional demo, offline snapshots, Keychain credentials, and provisional activity/record/segment views. See [docs/MOBILE.md](docs/MOBILE.md) for architecture and physical-phone connection requirements. It is installed on the owner’s iPhone; the private server is available through authenticated tailnet HTTPS. New activity-screen changes are validated on the simulator before device installation.

For the next agent, start with [PROGRESS.md](PROGRESS.md), then [docs/ROADMAP.md](docs/ROADMAP.md). Product intent is in [SPEC.md](SPEC.md); implemented behavior is documented here and in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) and [docs/ALGORITHMS.md](docs/ALGORITHMS.md).

## Run the existing installation

From the repository root:

```sh
# Existing fictional demo: three rides on the same route and one segment.
.venv/bin/skrita --data-dir data/demo serve
```

Open **http://127.0.0.1:8765**. This command includes a background worker; keep it running for imports to process. Stop with Ctrl+C. Closing the browser does not stop the worker. A sleeping Mac cannot process files until it wakes.

For a separate, empty personal library:

```sh
.venv/bin/skrita --data-dir data/personal serve
```

Use **Import activities** to select FIT, GPX, or TCX files. The original is archived before a worker decodes it. Alternatively, copy completed files into `data/personal/inbox/`; the worker checks every 30 seconds. Write incoming files with a `.part` extension and rename only when complete. ZIP/FIT.gz archives must be unpacked separately.

## Install from scratch

Python 3.12–3.14 is supported by the package configuration; this installation was tested on Python 3.13. Avoid the machine's default Python 3.15 for now.

```sh
python3.13 -m venv .venv
.venv/bin/python -m pip install -r requirements.lock
.venv/bin/python -m pip install -e '.[dev]'
.venv/bin/skrita --data-dir data/personal init
```

`requirements.lock` pins the dependency versions used for this implementation, including test tools. It is a pip-compatible version lock, not a hash-verified artifact lock. `pyproject.toml` declares compatible ranges. Runtime dependencies include FastAPI, Pydantic, the official Garmin FIT SDK, defusedxml, HTTPX, and Uvicorn.

## Command line

The `--data-dir` option precedes the command. Its default is `$SKRITA_DATA_DIR` or `./data`, relative to the current working directory. Always use an explicit directory when switching between the demo and personal library.

```sh
# Automatic Garmin sync (key in macOS Keychain; see docs/GARMIN.md).
.venv/bin/skrita --data-dir data/personal garmin connect
.venv/bin/skrita --data-dir data/personal garmin status
.venv/bin/skrita --data-dir data/personal garmin sync
.venv/bin/skrita --data-dir data/personal garmin compare      # Skrita vs Garmin summaries
.venv/bin/skrita --data-dir data/personal service install    # run server + sync at login

# Batch import; directories are scanned recursively. Decodes and analyzes by default.
.venv/bin/skrita --data-dir data/personal import /path/to/exports

# Queue only, then process in a separate worker.
.venv/bin/skrita --data-dir data/personal import /path/to/activity.fit --no-process
.venv/bin/skrita --data-dir data/personal worker --once
.venv/bin/skrita --data-dir data/personal worker

# Use this server mode when a separate worker is already running.
.venv/bin/skrita --data-dir data/personal serve --no-worker

.venv/bin/skrita --data-dir data/personal status
.venv/bin/skrita --data-dir data/personal doctor
.venv/bin/skrita --data-dir data/personal rebuild
.venv/bin/skrita --data-dir data/personal reparse --all
.venv/bin/skrita --data-dir data/personal reparse --import-hash HASH --no-process
.venv/bin/skrita --data-dir data/personal metadata ACTIVITY_ID
.venv/bin/skrita --data-dir data/personal metadata ACTIVITY_ID --expected-revision 0 --sport running
.venv/bin/skrita --data-dir data/personal metadata ACTIVITY_ID --expected-revision 1 --clear-sport
.venv/bin/skrita --data-dir data/personal history ACTIVITY_ID
.venv/bin/skrita --data-dir data/personal export activities.ndjson

# Backup destination must be new and outside the library directory.
.venv/bin/skrita --data-dir data/personal backup backups/first-snapshot
.venv/bin/skrita verify-backup backups/first-snapshot

# Restore destination must NOT already exist. Never overwrite a working library.
.venv/bin/skrita --data-dir data/restored restore backups/first-snapshot

# Generate demo data only in a new/empty library.
.venv/bin/skrita --data-dir data/new-demo demo
```

Originals, current and historically referenced canonical streams, and library metadata are included in snapshots, including soft-deleted activities and failed imports. The inbox, unreferenced temporary/orphan files, and credentials are not included. Export produces one source canonical activity plus effective metadata, overrides, current analysis and input provenance per NDJSON line; it is an interchange format, not a complete backup.

`rebuild` recalculates from the current canonical streams. `reparse` explicitly decodes archived originals with the installed parser and records successful decode history. Changed session counts or multi-session boundaries require explicit mapping and fail safely, retaining prior results. Metadata edits require the revision returned by `metadata`; null/clear restores the decoded source value. Edits preserve originals, invalidate old results immediately, and queue recalculation.

## What is implemented

- Content hashes and stable IDs prevent identical files from creating duplicate activities, including files arriving through different sources.
- FIT decoding verifies CRC and splits multiple sessions. GPX/TCX preserve available location, time, sensor values, laps, and track breaks. FIT timer events and device totals are retained.
- Statistics distinguish elapsed/timer/moving time, source/derived distance, filtered/device elevation, missing/zero sensors, and duration-weighted averages. Km/mile splits and independent Minetti GAP feed bounded aligned chart streams and the iPhone activity detail. Coverage, method names, and calculation versions accompany results.
- Distance best efforts and measured-power duration efforts feed personal records separated by sport. Exclusions and deletion tombstones affect rankings without altering originals.
- Audited name/sport overrides are separate from decoded recordings. Revision checks prevent lost edits and stale worker results; clearing an override restores the current source value.
- Dated heart-rate profiles feed independent, versioned time-in-zone/load calculations and daily fitness/fatigue/form trends. Missing data remains unknown; settings changes queue recalculation without changing originals or route results. The iPhone app caches and charts the same series.
- Full routes use directed ordered path alignment. Segments use endpoint crossings and full-path checks, support repeated laps, include pauses in elapsed time, and store timing uncertainty.
- Segment definition changes create new versions and backfill imported history. Old versions remain in the database.
- SQLite jobs support atomic claims, leases, heartbeat, bounded retries, explicit failures, and reprocessing. Provider sync checkpoints advance only after originals/jobs are durable.
- Local browser views expose activities, track outlines, records, routes, segments, imports, and jobs. UI layout and detailed charts are deliberately provisional.

## API

Open `/docs` for generated OpenAPI documentation. API requests never need a third-party map service. The minimal UI uses a local SVG track outline.

All writes require `X-Skrita-Client: local`, and browser writes must originate from the same host/port. The default server binds to loopback. Optional private token-file authentication protects API reads/writes/downloads and documentation; non-loopback CLI binding additionally requires TLS and an explicit allowed hostname. The native client supports token authentication; the browser prompts for its token. The private remote endpoint is tailnet-only. See [docs/MOBILE.md](docs/MOBILE.md) before configuring phone access.

Example file import:

```sh
curl -X POST 'http://127.0.0.1:8765/api/imports?filename=activity.fit' \
  -H 'X-Skrita-Client: local' \
  -H 'Content-Type: application/octet-stream' \
  --data-binary @activity.fit
```

Useful reads: `/api/status`, `/api/activities`, `/api/activities/{id}`, `/api/activities/{id}/stream`, `/api/records`, `/api/routes`, `/api/segments`, `/api/segments/{id}/efforts`, `/api/summary?timezone=America/Denver`, `/api/jobs`, `/api/imports`.

Track export: `GET /api/activities/{id}/export/{gpx|tcx|kml|geojson|csv|original}` returns a download with a sanitized `Content-Disposition` filename (`original` is the archived file byte-for-byte; GPX/KML/GeoJSON return 409 for an activity without GPS). Supported formats are listed as `export_formats` in capabilities (feature `activity_export`); `GET /api/activities/{id}/export` remains the canonical JSON.

Activity charts: `GET /api/activities/{id}/charts?axis=distance&max_points=2000` (also `axis=time`, 2–2,000 points). Rows share sample indices, block IDs and distance/time axes; clients must break lines between blocks and at null values. Calculation version and source provenance accompany the response. Full detail contains `analysis.splits.km` and `.mile`; list responses omit splits.

Activity context: `GET /api/activities/{id}/context?limit=50` (1–200 per effort collection, capability `activity_context`) returns stored best efforts and current-definition segment efforts with eligible-library ranks, total counts, and up to 10 recent matched-route activities. One SQLite read snapshot keeps ranks and exclusions consistent; no recording is reparsed. Route summaries carry analysis version, metrics and warnings, omitting splits. The iPhone and web detail screens consume this contract; ranks describe the current library, not achievements as of the original activity date.

Activity search: `GET /api/activities/search?q=trail&sport=running&start_from=2026-01-01&start_to=2026-03-31&timezone=America/Denver&limit=50` (capability `activity_search`) returns `{items, total, next_cursor, limit, order, pr_count_basis, sports}`. Pass `next_cursor` back as `cursor` for the next page; order is newest stored start first, ties by ID, unknown starts last. Keyword terms must all occur in the effective name (ASCII case-insensitive). Date bounds are inclusive calendar days in `timezone`. `GET /api/activities` keeps its plain-list, offset-paged contract. Items from both carry `pr_count`: the activity's best efforts that are records in the **current** library (the `/api/records` ranking), not achievements as of the activity date. See [ARCHITECTURE § Activity search](docs/ARCHITECTURE.md#activity-search-and-pagination) and [ALGORITHMS § Current-library PR count](docs/ALGORITHMS.md#current-library-pr-count-activity-lists).

Activity-card map previews: `GET /api/activities/{id}/preview?max_points=256` (2–512 points; `activity_preview`). Original sample indices and block IDs preserve continuity; clients must never join different blocks. Derived device-lap statistics: `GET /api/activities/{id}/lap-stats` (`activity_lap_stats`), with unchanged source totals, independently versioned calculations, coverage, warnings and stream/metadata provenance.

Home cards: `GET /api/home?tz=America/Denver&sport=running&as_of=2026-12-09` (capability `home_cards`; `tz` defaults to the training reporting timezone, `as_of` to today there, `sport` is optional) returns this week's totals with a 12-week series, streak in weeks, two-week training log, fitness trend, weekly Skrita HRR zone load with usual range, 30-day zone time, five most recent current-library best efforts and this-month vs last-month cumulative series. `GET /api/progress?range=7D|1M|3M|6M|YTD|1Y&tz=…&sport=…&as_of=…` returns distance, elevation gain, moving time and count totals, buckets and % change against the prior equal range. Both read stored analysis/training/effort results in one SQLite snapshot and never read recordings; weeks start Monday in `tz`. Methods: [ALGORITHMS § Home cards](docs/ALGORITHMS.md#home-cards-and-progress-home-method-100).

Activity photos: capability `activity_photos` supports private originals, metadata-free display/thumbnail JPEGs, ordering and cover selection via `/api/activities/{id}/photos`. The iPhone supplies derivatives and preserves the map/track on list cards. Photos are included in backups; see [storage and privacy contract](docs/ARCHITECTURE.md#activity-photos). Web photo controls and Garmin media import are not implemented.

Client capabilities and library identity: `/api/capabilities`. Metadata: `GET/PATCH /api/activities/{id}/metadata` (PATCH requires `expected_revision`; absent fields stay unchanged, null clears). History: `/api/activities/{id}/history`. Reparse one original: `POST /api/imports/{hash}/reparse`. Available override categories: `/api/sports`.

Training calendar: `GET /api/training/log?year=2026&month=12` and `GET /api/training/calendar?year=2026` (capability `training_log`) return stored-result weekly/day and annual/month totals with optional `tz` and `sport` filters. The iPhone Training tab opens the weekly log and year view. Missing-value counts and current-library PR semantics remain explicit.

Training settings: `GET/PUT /api/training/settings`; revision history: `/api/training/settings/history`; individual load/coverage/zones: `/api/activities/{id}/training`; daily trends: `/api/training/series?start=2026-01-01&end=2026-02-01`. See [training configuration](docs/TRAINING.md) for the JSON input and missing-data rules. No personal heart-rate values are configured by default.

Creating a segment uses a name, activity ID, and zero-based inclusive start/end sample indices. Stream pagination returns the offset and total count. The browser displays at most the first 10,000 samples; API pagination exposes the rest. Segment creation from visual track selection is future work.

## Verification

```sh
.venv/bin/pytest -q
.venv/bin/ruff check src tests scripts
.venv/bin/ruff format --check src tests scripts
node --check src/skrita/static/app.js
.venv/bin/python scripts/benchmark.py
```

Tests generate fictional recordings, including actual FIT binary files using Garmin's encoder. They do not need network access, a Garmin account, or personal data. Coverage includes numerical semantics, malformed files, matching adversaries, database/job concurrency, backup round trips, source checkpoint replay, HTTP boundaries, and end-to-end processing. The currently installed Starlette emits a test-client deprecation warning for HTTPX; requests/tests still pass. The CI configuration is supplied for future use; it has not run on a remote service.

## Next milestones

See [docs/ROADMAP.md](docs/ROADMAP.md) for the ordered plan and [docs/PARITY.md](docs/PARITY.md) for status against Strava's statistics.

No Strava subscription should be canceled based solely on this prototype. The live automatic-import and real-recording validation gates in the specification remain open.
