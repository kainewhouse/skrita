# Running and operating Skrita

Installation, daily operation and the command line. The HTTP API is in [API.md](API.md), Garmin sync in [GARMIN.md](GARMIN.md), and phone access in [MOBILE.md](MOBILE.md).

## Install

Python 3.12–3.14 is supported; CI runs the tests on all three. Python 3.15 is outside the declared range.

```sh
python3.13 -m venv .venv
.venv/bin/python -m pip install -r requirements.lock
.venv/bin/python -m pip install -e '.[dev]'
.venv/bin/skrita --data-dir data/personal init
```

`requirements.lock` pins the dependency versions used for this implementation, including test tools. It is a pip-compatible version lock, not a hash-verified artifact lock. `pyproject.toml` declares compatible ranges. Runtime dependencies include FastAPI, Pydantic, the official Garmin FIT SDK, defusedxml, HTTPX, and Uvicorn.

## Run

From the repository root:

```sh
# Fictional demo: three rides on the same route and one segment. Generate it once,
# in a new or empty library; afterwards only the second command is needed.
.venv/bin/skrita --data-dir data/demo demo
.venv/bin/skrita --data-dir data/demo serve
```

Open **http://127.0.0.1:8765**. This command includes a background worker; keep it running for imports to process. Stop with Ctrl+C. Closing the browser does not stop the worker. A sleeping Mac cannot process files until it wakes.

For a separate, empty personal library:

```sh
.venv/bin/skrita --data-dir data/personal serve
```

Use **Import activities** to select FIT, GPX, or TCX files. The original is archived before a worker decodes it. Alternatively, copy completed files into `data/personal/inbox/`; the worker checks every 30 seconds. Write incoming files with a `.part` extension and rename only when complete. ZIP/FIT.gz archives must be unpacked separately.

## Command line

The `--data-dir` option precedes the command. Its default is `$SKRITA_DATA_DIR` or `./data`, relative to the current working directory. Always use an explicit directory when switching between the demo and personal library.

```sh
# Automatic Garmin sync (key in macOS Keychain; see docs/GARMIN.md).
.venv/bin/skrita --data-dir data/personal garmin connect
.venv/bin/skrita --data-dir data/personal garmin status
.venv/bin/skrita --data-dir data/personal garmin sync
.venv/bin/skrita --data-dir data/personal garmin compare      # Skrita vs Garmin summaries
.venv/bin/skrita --data-dir data/personal service install    # run server + sync at login

# Today's guidance and the numbers behind it, as JSON.
.venv/bin/skrita --data-dir data/personal insights

# Optional AI coach. --preview prints what would be sent; without it, a note is written now.
.venv/bin/skrita --data-dir data/personal coach --preview
.venv/bin/skrita --data-dir data/personal coach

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

`rebuild` recalculates from the current canonical streams. `reparse` explicitly decodes archived originals with the installed parser and records successful decode history. Changed session counts or multi-session boundaries require explicit mapping and fail safely, retaining prior results. Metadata edits require the revision returned by `metadata`; null/clear restores the decoded source value. Sport edits invalidate old results immediately and queue recalculation. Display names change labels and search only. Both preserve originals.

## Coach

Add `--coach` to `serve` or `service install` to get a written note each morning. This sends a health summary to Anthropic, OpenAI or OpenRouter through whichever of Claude Code, Codex and OpenCode is installed and signed in, in that order ([details](ALGORITHMS.md#coach-110)). Codex is also found inside the ChatGPT app. Reinstall the service without the flag to turn it off. `skrita coach --provider claude|codex|opencode` tests one of them. In one test on demo data, a note from the paid fallback, Fable through OpenRouter, cost $0.17.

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
- Local browser views expose activities, track outlines, records, routes, segments, imports, and jobs. The iPhone app is the main interface.

## Verification

```sh
.venv/bin/pytest -q
.venv/bin/ruff check src tests scripts
.venv/bin/ruff format --check src tests scripts
node --check src/skrita/static/app.js
.venv/bin/python scripts/benchmark.py
```

Tests generate fictional recordings, including actual FIT binary files using Garmin's encoder. They do not need network access, a Garmin account, or personal data. Coverage includes numerical semantics, malformed files, matching adversaries, database/job concurrency, backup round trips, source checkpoint replay, HTTP boundaries, and end-to-end processing. The currently installed Starlette emits a test-client deprecation warning for HTTPX; requests/tests still pass. GitHub Actions runs the Python checks on every push (`.github/workflows/ci.yml`). The iPhone tests run locally; see [mobile/ios/README.md](../mobile/ios/README.md#tests).

## Route discovery

Use **Home → Explore routes and segments** to scan or update suggestions. The equivalent command is `.venv/bin/skrita --data-dir data/personal discover`. It opens SQLite read-only and verifies archived streams when building sketches. Private compressed GPS sketches and the atomically replaced report live under the library's ignored `discovery/` directory. Treat these as sensitive. They are disposable, excluded from backups and can be regenerated after restore. Stale sketches can remain on disk after an activity is deleted. The scan runs independently of the import queue. An interrupted scan must be requested again. See [the discovery method](ALGORITHMS.md#route-discovery-110).
