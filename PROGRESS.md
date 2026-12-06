# Implementation progress and agent handoff

Updated: 2026-12-06. Read this file first, then README.md and the relevant document in docs/.

## Assignment and boundaries

Build the foundation of a personal Strava replacement. Prioritize ingestion, parsing, route identification, statistics, records, recoverability, and handoff over detailed UI. The user has authorized continued implementation; do not wait for optional UI preferences to do independent foundation work.

- Git repository on `main`, pushed to the public GitHub repository `kainewhouse/skrita`. Everything committed is public.
- The ordered plan lives in docs/ROADMAP.md; Strava comparison status in docs/PARITY.md.
- No personal recordings, Garmin credentials, or confirmed sports/devices have been provided. Every fixture and demo is fictional.
- Preserve originals. Never silently alter results to imitate Strava.
- Garmin automatic sync does **not** work yet. The official discovery/download contract and account access remain unverified; see docs/GARMIN.md.
- Use `.venv/bin/python` (3.13.5), not the system Python 3.15. Package support is declared for 3.12–3.14; only 3.13 has been exercised locally.
- Follow AGENTS.md and the user's delegation/model policy. No subagents have been used because the primary's eligibility under that policy was not established.

## Completed foundation before this continuation

- Python package, pinned dependencies, Makefile, and supplied (not remotely executed) CI matrix.
- Immutable SHA-256 original archive and canonical gzip streams; fsync/atomic writes/checksum reads; SQLite WAL and migrations 001–003.
- FIT via official Garmin SDK with CRC checking and multi-session handling; GPX/TCX, timestamps, track continuity, laps, sensors, source totals, FIT timer intervals.
- Deterministic elapsed/timer/distance/sensor/work statistics and distance/power best efforts with provenance, coverage, anomalies, and sport-separated rankings.
- Directed ordered whole-route grouping; personal segment definitions/versioning/backfill, actual endpoint crossings, full-path validation, repeated laps, timing uncertainty.
- Atomic job claims, leases/heartbeat, retry/backoff, final-attempt recovery, manual retries, and running-job reruns. Stable inbox watching and transient worker-cycle recovery.
- Import/content deduplication, explicit changed-source conflicts, tombstones/restore, durable effort exclusions independent of derived rows.
- Provider-neutral checkpoint/replay contract and mocked Garmin token client scaffold. No live provider is enabled.
- Loopback FastAPI/CLI, provisional browser inspection interface, doctor, NDJSON export, portable SQLite/blob backup/verification/restore.
- Fictional three-ride demo with one segment, local SVG route outlines, no map-service dependency.

## Prior verification (observed, not new claims)

- Full suite: **49 passed, 1 upstream Starlette HTTPX deprecation warning** in 1.22 s.
- Ruff lint and format checks passed (31 files); JavaScript syntax and earlier compileall passed.
- CLI demo rebuild: 3 processed. Doctor on original and restored libraries passed: 3 originals, 3 streams, no FK errors, no failed jobs. Backup had 7 manifested files; NDJSON export had 3 activities.
- Synthetic 7,201-sample/two-hour benchmark: first import 0.244 s, segment backfill 0.195 s, repeated import/match 0.302 s; zero failed jobs, one route, two efforts. Not a large-history or real-recording benchmark.
- Browser inspection confirmed three demo activities, summary/records/route, segment times 190/200/220 s, activity detail/sensors/outline, and sport-filter reset. No console warnings/errors in the final pass. The empty sport-query bug was fixed and regression tested.
- Important correctness fixes already covered: FIT session endpoint inclusion, segment partial-boundary rejection, stale segment-effort removal, independent review persistence, backfill/job-finish race, scan/stat disappearance, transient worker recovery.

## Current continuation — in progress

The user said “Continue.” Selected the next foundational work:

1. Reversible, audited activity metadata overrides (especially sport), preserving source data and invalidating affected derived results.
2. Explicit archived-file reprocessing, successful decode provenance/history, and safe handling of parser session-layout changes.
3. Concurrency guards so results from old metadata/streams cannot overwrite newer inputs; API/CLI support and regression coverage.

This section is a working checkpoint, not a completion claim. Implementation and verification for these additions are not yet complete.

## Files and entry points

- README.md: setup, run commands, API and CLI overview.
- docs/ARCHITECTURE.md: persistence, job, provider, backup and extension contracts.
- docs/ALGORITHMS.md: formulas, units, interpolation, quality gates and matching limitations.
- docs/GARMIN.md: exact connector gap and live acceptance plan.
- docs/VALIDATION.md: tests, benchmark, browser observations, remaining gates.
- src/skrita/: models, parsers/, analysis.py, geo.py, matching.py, library.py, jobs.py, worker.py, storage.py, db.py, providers/, backup.py, diagnostics.py, api.py, cli.py, static/.
- tests/: deterministic unit/integration/HTTP tests; conftest.py includes a real binary FIT fixture generator.
- scripts/benchmark.py: reproducible simple synthetic performance check.
- SPEC.md remains the product target; RESEARCH.md contains initial external research.

## Processes and local artifacts

At the start of this continuation, no demo/API/worker process was running (verified process inventory). Earlier demo sessions/PIDs were stopped; do not assume those identifiers still refer to the app. The in-app browser tab may remain open at http://127.0.0.1:8765.

Start after code/migrations stabilize:

```sh
.venv/bin/skrita --data-dir data/demo serve --port 8765
```

Ignored synthetic artifacts retained:

- data/demo
- backups/demo-foundation-2026-12-06
- data/restore-check-2026-12-06
- data/demo-export.ndjson

Backup/restore destinations must be new; do not overwrite existing artifacts. No credentials have been stored.

## Known limitations

The ordered plan is in docs/ROADMAP.md. The items below are limitations to keep in mind.

- Verify official Garmin endpoint/token schemas and account terms, implement OS credential storage and a persistent poller, then validate a real device-to-Connect-to-app transfer. Do not guess endpoints or claim folder watching equals Garmin sync.
- Obtain user-supplied representative FIT/GPX/TCX files and labeled repeated routes/segments. Current matching has synthetic coverage only; no real-data accuracy gate has passed.
- Changed bytes for an existing provider ID currently raise SourceRevisionError; implement revision review before provider edit reconciliation. Re-encoded duplicates are not merged automatically.
- Streams load in memory (100 MiB files / 500k samples); decode is not subprocess-isolated. Match computation currently holds a SQLite write transaction. Prefer one worker; large catalogs and true execution fencing need work.
- Route identity can depend on import order; shifted loop starts, complex trails, near-parallel paths, dense geography, and resampling caps need validation.
- Remote authentication/deployment is absent. Loopback protections are not identity authentication.
- UI is an inspection shell. Moving-time policy, elevation filtering, zones/load, splits, richer charts and feature preferences remain for later.
- Only local Python 3.13 was tested; CI/other Python versions/live Garmin remain unverified.

### Continuation checkpoint — metadata, reprocessing, iPhone

- User confirmed **iPhone first**. Native SwiftUI project now lives in `mobile/ios/`; detailed UI remains provisional. No Android work is selected.
- Backend adds migrations 004 (audited reversible metadata + input revisions), 005 (successful decode history and preserved canonical revisions), 006 (stable library identity).
- Sport/name overrides preserve decoded source data; optimistic revision conflicts return HTTP 409. Edits clear all derived data immediately and queue reanalysis. Stale in-flight calculations cannot overwrite newer metadata/streams. Route identities now include sport and geometry; matching version is 1.3.0.
- `reparse` explicitly re-decodes archived originals. Successful snapshots are retained and included in backup/doctor. Ambiguous session count or multisession boundary changes fail without changing the prior activity mapping. No automatic source-revision reconciliation was added.
- API/CLI support metadata/history/reparse. Optional private token-file authentication protects API and documentation. Non-loopback CLI binding requires token + TLS + explicit host. No service has been exposed remotely and no real access token was created.
- New backend checks: **64 tests passed**, Ruff lint passed. Demo migrated/reparsed: 3 imports / 6 jobs; doctor passed, no failures/FK errors.
- iPhone code: typed Foundation API client, version/capability handshake, HTTPS/token checks, rejected redirects, Keychain storage, atomic disposable offline cache, connection-generation fencing, activity/record/segment/settings screens, file-upload path. Synthetic demo fixture is generated from the actual Python API by `scripts/export_mobile_fixture.py`.
- Native core initially passed 5 tests, with optional live-contract test skipped; a live rerun is in progress. Simulator app build succeeded with one nonfunctional AppIntents metadata warning. UI/integration validation still in progress; do not claim a physical-phone connection.
- Running demo: session **40006**, observed PID **99230**, `http://127.0.0.1:8765`, command `.venv/bin/not-strava --data-dir data/demo serve --port 8765` (pre-rename; still running old code as of the rename checkpoint below); includes worker. Stop through session Ctrl-C if needed; verify process identity before using a PID.
- Dedicated simulator created for this work: **Not Strava Foundation** (named before the rename), iPhone 17 Pro / iOS 26.5, UUID **AFDE2B10-E5E9-46EA-92BF-3768CD89A96E**. Existing unrelated simulators were not reused or changed.
- Build log `/tmp/not-strava-ios-build.log`; UI test log `/tmp/not-strava-ios-tests.log`. Xcode 26.6, Swift 6.3.3, XcodeGen 2.49.0. Native Swift language mode 5, deployment target iOS 17.

### Checkpoint — Git, rename to Skrita, roadmap docs (2026-12-06)

- Initialized Git and published to the public repository `kainewhouse/skrita`. Commits use the GitHub no-reply address. Before publishing, the README's absolute home path was removed; secrets scan found none.
- Renamed the product to **Skrita**: Python package `skrita`, CLI `skrita`, environment variables `SKRITA_DATA_DIR` / `SKRITA_TEST_URL`, API write header `X-Skrita-Client` (breaking for any old client), iOS project/targets `Skrita` / `SkritaCore`, bundle IDs `local.skrita.*`, Keychain service `local.skrita.ios`.
- **Deliberately unchanged:** the stable-ID namespace `not-strava:` in `library.py` (`_ID_NAMESPACE`). Changing it would change every activity/segment ID and break existing libraries and backups.
- The local checkout folder is still `~/projects/not-strava`; renaming it requires recreating `.venv` (absolute paths) and stopping the demo server.
- The demo server (PID 99230) was left running with pre-rename code; restart it with `.venv/bin/skrita --data-dir data/demo serve --port 8765`. The old `.venv/bin/not-strava` entry point no longer works.
- Verification after rename: **65 Python tests passed** (1 known Starlette warning), Ruff lint and format clean, JS syntax OK, `skrita --help` works. Xcode project regenerated with XcodeGen; Swift core **6 tests, 1 skipped (live contract), 0 failures**; simulator app build succeeded.
- Added docs/ROADMAP.md (single ordered plan), docs/PARITY.md (Strava statistic status), ALGORITHMS.md "Training load and fitness (proposed)" with open choices for the user, and GARMIN.md "Bulk history import". README next-milestones now links to the roadmap.
