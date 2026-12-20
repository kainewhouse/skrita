# Implementation progress and agent handoff

Updated: **2026-12-19**. Read this file, then [docs/ROADMAP.md](../ROADMAP.md), [docs/OPERATIONS.md](../OPERATIONS.md), and the relevant architecture/algorithm document. ROADMAP is the only ordered to-do list; PARITY tracks comparable statistics. The newest checkpoints at the end of this file supersede older sections where they disagree.

## Current state

**Skrita is in daily use on the owner's real data.** Automatic Garmin sync runs from a login service, with the full history (2014–2026) in `data/personal`, and is reachable over the owner's private Tailscale network. See the 2026-12-08 checkpoints below. The repository is public (`kainewhouse/skrita`, branch `main`; compare with `origin/main` for what is not pushed yet); the checkout is still `~/projects/not-strava`. Everything committed is public: never commit personal recordings, summaries, identifiers, keys or tokens.

Use `.venv/bin/python` / `.venv/bin/skrita`; Python is 3.13.5. The machine's default Python 3.15 is outside the declared 3.12–3.14 package range.

**Before restarting servers, editing migrations or bumping method versions, note the login service** (`skrita --data-dir data/personal service status`): it owns the personal library. Reinstall it with the same flags to restart on new code (see the operations checkpoint).

## User decisions and scope

- Build scaffolding, data pipelines and initial processing paths before detailed feature/UI choices. Continue independent foundation work without waiting for optional preferences.
- **iPhone first**, explicitly confirmed.
- **Configurable five heart-rate-reserve zones, weights 1–5, and 42-/7-day fitness/fatigue periods**, explicitly confirmed December 6. No personal max/rest HR values were provided or invented.
- Sports/devices/sensors, years of real history, detailed Strava usage, and physical-phone connectivity preferences remain unresolved. See ROADMAP/SPEC; do not create duplicate ordered plans here.
- Preserve originals, source values and calculation provenance. Never silently adjust records to mimic Strava.

## Implemented foundation

- Python package/FastAPI/SQLite/CLI; immutable SHA-256 original and canonical gzip archives, fsync/atomic writes, checksum reads, deterministic identities, migrations.
- Official Garmin FIT SDK with CRC and multisession decoding; GPX/TCX; timestamp/continuity/lap/timer/sensor/source-summary preservation.
- Deterministic elapsed/timer/distance/weighted sensor/work statistics; distance and measured-power efforts; sport-separated rankings, exclusions, tombstones/restore.
- Directed ordered route grouping and personal segment matching/versioning/backfill; endpoint crossings/full path checks, repeat laps, uncertainty and synthetic-only diagnostics.
- Durable leased jobs, heartbeat, bounded retries/recovery, rerun races handled, idempotent imports, stable inbox. Failed inbox submissions retry unchanged files; transient storage errors no longer strand them.
- Reversible audited name/sport overrides, optimistic revision checks, immediate derived invalidation, stale-worker guards. Source canonical recordings remain unchanged.
- Explicit `reparse` of archived originals; successful decode history and retained canonical revisions included in backup/doctor. Ambiguous session count/multisession boundary changes fail without remapping existing edits.
- Provider-neutral cursor/checkpoint replay contract; Garmin token scaffold has mock tests only. Discovery/download still raises not-configured.
- Loopback browser inspection UI, API, export, doctor, portable backup/verify/restore. Optional private token-file auth, TLS/explicit-host requirements for non-loopback; no remote deployment performed.
- Native SwiftUI client, typed Foundation transport, capability/version handshake, Keychain token storage, offline snapshot, connection-generation fencing, activity/record/segment/settings views, foreground Files-upload path, provisional Training chart.

## Training work completed in this continuation

Owning modules: `src/skrita/training.py` (pure calculations/models) and `training_store.py` (settings/history/queue/persistence); new migration `007_training.sql`.

- Library-wide dated max/rest HR profiles (optional threshold stored but unused by HRR v1), explicit reporting timezone, configurable zone lower bounds/weights/coverage and trend periods. No personal profile in a new library.
- Settings are complete, immutable revision snapshots with `expected_revision` conflicts. Changes invalidate only training results and enqueue `training` jobs, without rebuilding general metrics/routes.
- Training jobs carry stream/metadata/settings/method versions; commits recheck all inputs and deletion state. Existing libraries enqueue missing training results at startup using deduplicated keys.
- Valid positive HR integrates left-held, timer-clipped continuous intervals. Missing/zero HR differs from measured below-zone exposure (zero load). Exact lower boundaries enter the higher zone; above-max HR is flagged. At least 50% coverage by default; accepted partial exposure is not extrapolated.
- Invalid/non-monotonic time suppresses load. A device timer total implying pauses without pause locations yields `unlocated_timer_pauses` and null load. This conservative policy needs comparison with real device files.
- Activity profile/date selection follows its start date in the reporting timezone; overnight activity load stays on that start day. No profile is extended backward. Sport-specific profiles are not yet implemented.
- Daily series uses earlier history to initialize requested windows, distinguishes incomplete from rest, carries state on incomplete days, and flags warm-up/continuing incomplete history. Form uses yesterday's fitness minus fatigue. Pre-history values stay null. Rest-day inference assumes imported history is complete; it does not prove Garmin backfill completeness.
- API: settings GET/PUT/history, per-activity load, daily series. CLI: `training-settings [--file ...] [--no-process]`, `training-series --start ... --end ... [--sport ...]`.
- Native DTO/cache includes optional training series, with capability-gated fetch in the server timezone. The Training tab charts the server's series and displays recent loads and missing-data indicators. Native settings editing remains a refinement.
- Methods/input examples: docs/ALGORITHMS.md and docs/TRAINING.md. PARITY and ROADMAP updated.

## Exact verification (December 6; newer results are in the checkpoints)

Completed locally on December 6:

- `.venv/bin/pytest -q`: **83 passed, 1 warning**, final run 5.90 s. Warning is the known upstream Starlette HTTPX test-client deprecation.
- Ruff lint passed; Ruff format check: **40 files already formatted**. JavaScript syntax passed. `git diff --check` passed. Markdown link/fence check passed for 12 documents before this handoff rewrite.
- Native core: **6 tests passed, zero skipped** with `SKRITA_TEST_URL=http://127.0.0.1:8765 swift test`. Includes real Python HTTP decoding of capabilities, training series and segment efforts, plus fixture/transport/cache/policy tests.
- Simulator: **1 hosted Keychain test + 2 UI tests passed**. Verified credential create/read/rotate/delete; demo navigation including Training; live synthetic backend connection; app relaunch. Result: `mobile/ios/DerivedData/Logs/Test/Test-Skrita-2026.12.06_22-47-33--0700.xcresult` (ignored).
- Earlier UI runs had failed, not passed. Screenshot diagnosis showed unsigned simulator apps could not access Keychain. Corrected commands use **`CODE_SIGN_IDENTITY=-`** (local ad-hoc signing), not `CODE_SIGNING_ALLOWED=NO`. The first-launch bundled demo also no longer depends on Keychain. No Apple account/signing team was used.
- Xcode 26.6, Swift 6.3.3, XcodeGen 2.49.0; Swift language mode 5, iOS 17 deployment target, iOS 26.5 simulator. Build succeeded. Nonfunctional AppIntents metadata and simulator accessibility/measurement diagnostics were emitted; test action completed successfully.
- New synthetic demo: three loads approximately **20, 22, 19**. First-day fitness = 20/42, fatigue = 20/7, form = 0. No personal physiology is implied.
- CLI backup/verify/restore: **7 manifested files**; restored doctor passed with **3 originals / 3 streams, no FK errors, no failed jobs**. Training settings and complete daily series matched the restored snapshot exactly.
- Updated synthetic 7,201-sample/two-hour benchmark (one route/one segment): first import **0.302 s**, segment backfill **0.256 s**, repeated import/match **0.335 s**, zero failed jobs, one route group, two segment efforts. Not a real-data/large-history benchmark.
- Remote CI results were not inspected; tests above are local. No physical phone, authenticated HTTPS endpoint, real Garmin data, or real Files-provider upload has been validated.

## Running processes and artifacts (December 6; no longer running)

**Demo server left running** at http://127.0.0.1:8765 with the synthetic training library:

```sh
.venv/bin/skrita --data-dir data/training-demo serve --port 8765
```

Observed server PID **15269**, tool session **79305**; includes a background worker. Stop via that session's Ctrl-C if still available, otherwise verify PID identity before signaling. Do not reuse historical PID 99230/session 40006; they were absent when this continuation resumed. Stop old API/workers before changing method versions or migrations.

Dedicated simulator: **Not Strava Foundation** (name predates product rename), iPhone 17 Pro / iOS 26.5. It is booted, with `local.skrita.ios` installed. The fictional demo was relaunched after tests. Other simulators were not modified. Temporary logs `/tmp/skrita-ios-build.log`, `/tmp/skrita-ios-tests.log`; temporary synthetic screenshots may disappear.

Ignored synthetic artifacts retained:

- `data/training-demo` — current server, explicitly fictional max/rest HR 190/60.
- `backups/training-foundation-2026-12-06` — verified snapshot.
- `data/training-restore-check` — verified restore.
- Earlier `data/demo`, `backups/demo-foundation-2026-12-06`, `data/restore-check-2026-12-06`, `data/demo-export.ndjson` — historical synthetic checks.

Backup/restore destinations must be new. No real credentials or recordings were stored. Hosted Keychain tests used a synthetic token and removed it afterward.

## Continuing safely (December 6; versions and Garmin/phone limits are superseded)

Use docs/ROADMAP.md for priority. Real-history import/accuracy, Garmin live sync, and physical-phone connectivity require inputs not currently supplied. Additional local work must preserve the existing synthetic-only validation limits.

- The product rename changed package/CLI to `skrita`, env vars to `SKRITA_DATA_DIR` / `SKRITA_TEST_URL`, write header to `X-Skrita-Client`, native targets to `Skrita` / `SkritaCore`, bundle/Keychain IDs to `local.skrita.*`.
- **Preserve `_ID_NAMESPACE = "not-strava:"` in library.py.** It deliberately survived the rename so activities, segments, backups and reviews retain identity.
- Versions now: canonical schema **1**, parser **1.0.1**, general analysis **1.1.0**, matching **1.3.0**, training **1.0.0**; migrations **001–007**. Add migrations rather than modifying applied SQL.
- Changed bytes for a provider ID still raise SourceRevisionError; no source revision activation/fuzzy merge workflow exists. Session remapping is intentionally blocked when identity is ambiguous.
- Matching remains synthetic-only; route identity can depend on import order, shifted loop starts and near-parallel/complex geometry are unresolved. Streams load in memory (100 MiB / 500k sample caps). Match computation holds a SQLite write transaction; prefer one worker. True distributed write fencing is not implemented.
- Training scores with accepted partial HR are partial observed load, not corrected totals; activity diagnostics expose that distinction. HR settings are library-wide. Missing data/history assumptions and pause ambiguity must remain visible.
- iPhone cache is foreground/read-oriented; segment effort histories need a connection. No background upload queue, GPS recording, HealthKit, Watch app, or Android implementation. Token-protected browser UI still lacks a login form. No network endpoint was exposed beyond localhost.
- Public-repository hygiene: keep personal files/settings, keys, caches, exports and backups ignored. Synthetic fixture regeneration: `.venv/bin/python scripts/export_mobile_fixture.py`; never use real library output.

- FIT fix: real Garmin trail-run file had session/lap `timestamp` equal to `start_time`, giving end==start, elapsed 0 and `invalid_timer_total`. Parser now widens session end to `max(timestamp, start + total_elapsed_time)` (PARSER_VERSION 1.0.1); regression test uses `fit_bytes(stale_session_timestamp=True)`.

### Checkpoint — automatic Garmin sync (2026-12-08)

- **Garmin sync works against the user's live account** via the Personal API. Key stored only in the macOS Keychain (`skrita.garmin.personal-api-key`); `src/skrita/secrets.py` reads it. Observed API contract and behavior: docs/GARMIN.md.
- New: `src/skrita/sync.py` (`GarminSync`: per-library opt-in, backfill then incremental, 15-minute wall-clock polling thread, backoff, per-activity failure tracking), migration 008 (`sync_state.enabled/last_attempt`, `provider_failures`), CLI `skrita garmin connect|sync|status|disconnect`, `serve/worker --no-garmin`. `/api/status` reports real Garmin state; `garmin_sync` capability is true; iOS status model tolerates the new fields.
- Real-data fixes: FIT session end now uses `start_time + total_elapsed_time` when the device writes `timestamp == start_time` (parser 1.0.1); old Garmin uploads arrive as TCX/GPX inside the ZIP and are accepted.
- Personal library: `data/personal` (ignored). Server for it: `.venv/bin/skrita --data-dir data/personal serve --port 8766` (8765 is used by the training demo). The first backfill of about 2,024 activities (2014–2026) was started 2026-12-08 and resumed once after a restart, which skipped already-imported activities as designed.
- Verification: **90 Python tests passed** (1 known Starlette warning), Ruff clean, JS syntax OK; Swift core 6 tests (1 live test skipped), simulator build succeeded.
- Not yet: run at login, key-expiry warning, measured watch-to-Skrita latency, Garmin edit/deletion reconciliation, comparison with Garmin summary values.

### Checkpoint — Garmin comparison discrepancies (2026-12-08)

- Parser 1.1.0: FIT activity end = latest of last timed record, last timer event and `start + total_elapsed_time`; the session `timestamp` is the summary save time (minutes to hours late in real files) and is only a fallback. Single-session starts widen to earlier records (alpine skiing). Timestamps more than 7 days from start are ignored (`implausible_timestamp_ignored`). Multi-session record windows are clipped at the next session's start. Reparse now identifies multi-session legs by start only, so refined ends no longer fail with "explicit session mapping".
- Analysis 1.2.0: a monotonic recorded distance stream's plausible increase across gaps > 30 s counts toward total distance (`gap_bridged_m` detail, included in coverage); gaps still split best-effort windows. GPS chords across gaps still do not count.
- `geo.resample` clamped a one-ulp floating-point overrun that crashed route matching (the live library's 15 failed analyze jobs).
- Verified on a restored copy only (aggregate results in docs/VALIDATION.md): elapsed within 2 s 0.5% → 96.4%, distance 94.0% → 94.9%, timer 96.3% → 96.6%; zero failed jobs. **The live `data/personal` library still holds parser 1.0.1 / analysis 1.1.0 results**: after the login service restarts on the new code, run `skrita --data-dir data/personal reparse --all`.
- Known remaining: alpine-skiing elapsed/timer differ from Garmin by design (wall-clock vs run-based device totals); foot-sport distance below device totals where implausible jumps are excluded; 7 old TCX activities get `invalid_timer_total` because lap timer totals exceed the trackpoint span by 1–2 s (pre-existing).
- Verification: 102 Python tests passed, Ruff check/format clean.

### Checkpoint — operations, Sync now, remote access (2026-12-08)

- **Login service:** `src/skrita/service.py`, CLI `skrita service install|uninstall|status`. LaunchAgent `local.skrita.server` (`~/Library/LaunchAgents/local.skrita.server.plist`) runs `serve --port 8766` for `data/personal` with KeepAlive; logs at `data/personal/logs/server.log`. `install` waits for the old job to exit, so reinstalling is the restart. Current install command (the host is the owner's Tailscale name; read it from the existing plist rather than this file):
  `.venv/bin/skrita --data-dir data/personal service install --access-token-file data/personal/server-access.token --allow-host <mac>.<tailnet>.ts.net`
- **Key expiry:** migration 009 adds `sync_state.key_expires_on`; `skrita garmin key-expiry --expires-on YYYY-MM-DD` (set to 2027-12-08, a one-year key). Warning 14 days ahead in logs, `garmin status`, `/api/status` and the web page.
- **Garmin summaries and comparison:** migration 009 `provider_summaries` stores every listed activity's Garmin summary JSON (private, never export to the repo). `src/skrita/validation.py` / `skrita garmin compare`.
- **Latency (Gate 1):** `garmin status` field `newest_activity_end_to_stored_minutes` (Garmin end time → Skrita stored), reported only when under two days, i.e. for routinely synced activities.
- **Sync now:** `GarminSync.request()` wakes the polling loop; `POST /api/garmin/sync` (409 if not running/connected); capability `garmin_sync_now`; web button "Sync Garmin now"; iPhone Settings button. The serve loop always runs and checks `enabled()` each pass, so `garmin connect` needs no restart.
- **Remote access:** token file `data/personal/server-access.token` (0600, ignored). Web UI prompts once for the token and stores it in localStorage. Tailscale serve publishes **HTTPS port 8766** (tailnet only, not Funnel) to `127.0.0.1:8766`. Port 443 on the same Tailscale name belongs to the owner's OpenCode desktop app, which re-registers it; do not take 443. Known gap: web "Download original"/"Canonical JSON" links are plain anchors without the token.
- **Rate limits:** Garmin publishes no numeric Personal API limit. Usage is about 100 list requests/day plus one download per new activity; `Retry-After` and auth backoff are honored. The owner accepts daily polling plus Sync now if Garmin objects.
- **Physical iPhone:** the owner has a paid Apple Developer membership, an iPhone 18 Pro (iOS 27, replaced the iPhone 15 Pro on 2026-12-10) is paired, and an Apple Development certificate is installed. Device builds fail with "No Accounts" until the Apple ID is added in Xcode → Settings → Accounts. Keep the team ID out of the public repo: pass `DEVELOPMENT_TEAM=<team> -allowProvisioningUpdates` on the xcodebuild command line.
- **Data:** parser 1.1.0 / analysis 1.2.0 were committed (`cc939dc`); `reparse --all` was started on `data/personal` after the service restarted on the new code; afterwards rerun `garmin compare` on the live library.
- Versions now: parser **1.1.0**, analysis **1.2.0**, matching **1.3.0**, training **1.0.0**; migrations **001–009**.
- Verification: 102 Python tests, Ruff clean, Swift core tests, simulator build succeeded.

### Checkpoint — Strava walkthrough and UI plan (2026-12-08)

- Walked the owner's Strava iPhone app (iPhone Mirroring) and website (owner's Chrome session). **Strava opens a share sheet whenever it detects a screenshot on an activity screen**, which made app automation of activity pages impractical; the website covered those. Social features are out of scope by the owner's decision.
- New [docs/UI_SPEC.md](../UI_SPEC.md): screen-by-screen spec for Home stat cards, Activities list, Activity detail (map/photo carousel header, ⋯ menu with Export track in GPX/TCX/original/KML/GeoJSON/CSV), Training log/calendar, stats summary. PARITY.md “Used” column filled. ROADMAP reordered (items 5–11 are the UI path; item 6 moving time/splits/GAP is the prerequisite).
- Owner context learned: sports mainly trail running, cycling (with power), backcountry skiing; Garmin fēnix 7x; Strava holds about 16% more activities than Garmin Connect (open question in ROADMAP).
- Skrita installed on the owner's iPhone (see ROADMAP item 16).

### Checkpoint — roadmap item 6 started (2026-12-08)

- Design only, marked **planned** in docs/ALGORITHMS.md § Moving time, elevation, splits, GAP and chart streams. Covers moving-time thresholds and the 5 s minimum stop, median/average/dead-band elevation smoothing, the Minetti 2002 GAP polynomial, km/mile splits and an endpoint for charts of at most 2,000 points. No code changed. ANALYSIS_VERSION is still 1.2.0.
- A restored copy of the personal library for real-data tuning exists at `/private/tmp/claude-501/s/233568956787/scratchpad/item6-copy` (backup in `.../item6-backup`). It has not been rebuilt and no worker is running on it. Garmin summaries in that copy include `movingDuration`, `elevationGain`, `elevationLoss` and `avgGradeAdjustedSpeed`.
- Remaining: implement (suggested new module `src/skrita/activity_stats.py`, called from `analyze`, splits stored in the analysis JSON and stripped from `list_activities`); synthetic tests; tune thresholds on the copy and extend `compare_garmin` (moving_time_s → movingDuration, filtered and device gain → elevationGain); then update PARITY.md and VALIDATION.md.

### Checkpoint — end of session state (2026-12-08)

- Done and pushed: track export (`src/skrita/export.py`, `GET /api/activities/{id}/export/{fmt}`, capability `export_formats`, web Export selector); iPhone activity screen with MapKit track header and ⋯ → Export track via the share sheet (`df439cf`, `056031f`).
- Item 6 (moving time, elevation, splits, GAP, chart endpoint): design only, in ALGORITHMS.md (planned). Next agent: implement per that section; note trail runs arrive as sport `running` (sub-sport trail). A restored copy of the personal library for tuning may exist at the scratchpad path in the checkpoint above (temporary; recreate with backup/restore if gone).
- Next after item 6: fill the activity screen body (headline grid, splits, charts, laps, zones) against the item-6 fields, then items 8–11.
- The login service was reinstalled on the export-capable code (same flags as in the operations checkpoint).


### Checkpoint — activity statistics and iPhone body implementation (2026-12-08)

- Re-read the December 8 handoff and current source; began from clean `7dda50d` on `main`. Preserved the frozen ID namespace, original archives, applied migrations and root ignored `key` file. No manual Garmin sync ran, and no Garmin key was read by this work.
- Analysis **1.3.0**: shared accepted distance edges, moving-time/pace, filtered gain/loss with separate device totals, independent Minetti GAP, km/mile splits, bounded aligned chart endpoint (`activity_stats` / `activity_charts` capabilities). New pure module `activity_stats.py`; typed splits in analysis JSON, removed from list responses. No migration. ALGORITHMS records exact choices and source reference.
- Copied the personal library using backup/restore: ignored `backups/item6-2026-12-08` (5,038 files) → `data/item6-validation`. Snapshot included queued backfill/decode work; draining it produced 1,965 activities, so counts differ from the initial 1,880 decoded activities. Only this copy is used for tuning. The copy's workers do not start Garmin polling.
- Threshold sensitivity: deterministic 20-activity samples from each of six sports; retained 0.5 m/s for foot/other sports, lowered cycling 1.0 → 0.5 and alpine/cross-country skiing 0.5 → 0.3. These better retain slow movement in the observed data. This is comparison with Garmin, not labelled movement ground truth; exact numbers are recorded with final comparison in VALIDATION.
- iPhone body: headline grid, source calories, split-unit picker, linked distance charts/map selection, original device laps and HRR zones/load. A new synthetic detail fixture exercises the contract. Full detail needs a foreground connection; summary cache remains available. Remaining screen work is documented in MOBILE/ROADMAP; no invented lap GAP or sensor summaries.
- Verification so far: **135 Python tests passed** (one known Starlette warning), Ruff lint/format clean (48 files), JS syntax and diff whitespace clean; **8 Swift tests passed with zero skips** against the local synthetic API; **1 hosted Keychain + 2 UI tests passed** on the dedicated simulator, including new splits/charts and reconnect. Final simulator bundle: `mobile/ios/DerivedData/Logs/Test/Test-Skrita-2026.12.08_21-35-01--0700.xcresult`. An earlier UI run failed only on the stale expected wording “not configured” after Garmin now reports “not connected”; corrected the assertion.
- Device build succeeded using the existing development certificate/team in memory, never written to project settings. Private build/device metadata remains ignored under `data/item6-device`; installation follows validation/deployment.
- Synthetic performance (7,201 samples): import 0.346 s, segment backfill 0.299 s, repeated import/matching 0.450 s; zero failed jobs.
- Demo server restarted on current code at localhost port 8765 with `data/training-demo --no-garmin`, observed PID 39346, tool session 39707. Old session 79305/PID 15269 stopped cleanly. Personal login service remained on its existing running code during tuning.
- At this intermediate checkpoint, the second copy rebuild with final thresholds is still running (tool session 91415; ignored `data/item6-validation/final-rebuild.log`). The first rebuild finished. Do not treat this intermediate checkpoint as evidence of production deployment; a later checkpoint will record comparison and commit/deployment outcomes.


### Checkpoint — final copy validation before deployment (2026-12-08)

- Final-threshold rebuild completed: **1,965/1,965 at analysis 1.3.0; all 11,393 accumulated jobs succeeded, zero pending/failed**. Session 91415 exited. Aggregate comparison has 1,957 eligible activities; moving-time agreement improved 66.03% → 86.46% within max(5 s, 5%); filtered gain 95.11% within max(5 m, 10%). Full counts, differences and limitations are in VALIDATION.md. The copied library is idle and retained for reproducibility.
- Private aggregate reports: `data/item6-validation/comparison-before.json`, `comparison-proposed.json`, `comparison-final.json`, `moving-sensitivity.json`. They contain aggregate numbers only, but stay ignored with the copied library. The original private backup remains unchanged.
- ROADMAP item 6 is done. Item 7 is in progress: the requested native body foundation works; remaining parts of the full UI_SPEC screen are enumerated in ROADMAP/MOBILE. No changes were made to items 8–11.
- Public-file audit found no matches for the actual private hostname, signing team, device identifiers or serial number in the 26 changed/new public files checked. Personal data, build metadata/logs, backups and the untouched root `key` file are ignored. No credentials or personal recordings were added to fixtures.


### Checkpoint — committed, deployed and installed (2026-12-08)

- Implementation commit **`043737b`** was authored as requested and pushed to public `main`. The first commit attempt was not executed because automatic approval review hit a usage limit; after the user continued, the same approval path succeeded. No approval check was bypassed.
- Reinstalled `local.skrita.server` using arguments read from its existing plist. Verified the complete `ProgramArguments` list stayed identical: personal library, port **8766**, existing token file and allowed host. No Tailscale configuration or port 443 was touched. Observed new service PID **41287**. Login service owns the sole personal worker and normal Garmin polling; no manual `garmin sync` ran.
- Ran `skrita --data-dir data/personal reparse --all --no-process`: **2,024 originals queued**, zero failures at enqueue. `--no-process` deliberately leaves processing to the service rather than starting a competing worker. The live library now contains **2,030 activities**, more than the earlier validation snapshot; this checkpoint does not claim the copy covered those later activities.
- Live processing snapshot at **2026-12-08T21:50:34-07:00**: versions `[('1.2.0', 2030)]`; remaining `(kind, status, count)` = `[('analyze', 'queued', 203), ('decode', 'queued', 1826), ('decode', 'running', 1), ('training', 'queued', 203)]`; **0 failed jobs**. Reparse is still running. Old analysis remains visible until each analysis job completes; refresh the iPhone library as new statistics become available. Do not start another personal worker. On resumption, check read-only job/version counts, then run aggregate `compare_garmin(..., worst=0)` once the queue is drained and record the outcome. This is a pending deployment check, not a new ordered roadmap.
- Authenticated localhost API verification passed on port 8766: new chart capability present, chart response analysis version **1.3.0**, requested 10-point bound respected, list splits omitted. Credentials/activity identifiers were kept in memory and not printed. Existing private HTTPS routing was preserved, but this pass did not independently verify the phone's HTTPS UI connection.
- Signed device build installed successfully on the paired iPhone, preserving app data/Keychain. Launch attempt failed because the phone was locked; no bypass was attempted. The owner can unlock/open Skrita, or a later agent can retry launch after unlock. Physical-screen runtime verification remains open. Private inventory/build/install/launch logs are ignored under `data/item6-device`; never publish them or extract private identifiers into this document.
- Synthetic demo rebuilt with final thresholds and restarted: **http://127.0.0.1:8765**, `data/training-demo`, `--no-garmin`, PID **41429**, tool session **8214**. Session 39707/PID 39346 stopped cleanly. All validation-copy workers and deployment commands exited; only the demo session and managed personal service remain running.
- Required checks remain **135 Python / 8 Swift / 3 simulator tests passed**; only documentation changed after the final checks. Working code is deployed. Remaining full activity-screen work and later items remain in ROADMAP; library reprocessing and the locked-phone launch check are the immediate operational follow-up.


### Checkpoint — activity context integration (2026-12-09)

- Resumed the three delegated workstreams from clean committed baseline `ffeb880`: backend stored context, native cards/map, and web detail. Integration review was delegated back to the backend worker; the primary regenerated fixtures and performed cross-client validation. All workers are finished; no agent-owned edits remain pending.
- Added `activity_context.py` and `GET /api/activities/{id}/context?limit=50` with capability `activity_context`: one read snapshot, sport-separated record ranks, current-definition segment ranks, independent bounded collections and totals, recent route summaries capped at 10. Exclusions, deleted activities and metadata invalidation share existing derived-state rules. No schema/method versions changed: parser 1.1.0, analysis 1.3.0, matching 1.3.0, training 1.0.0, migrations 001–009.
- iPhone: capability-gated typed context, generation-fenced foreground fetch, route links, current top-three result cards, best efforts and segment ranks/uncertainty, full-screen MapKit map retaining chart selection and discontinuities. Detail is still not cached offline. Legacy servers without chart capability show only start/finish markers because their thinned coordinates lack gap metadata.
- Web: statistics, km/mile splits, linked bounded charts and full-activity sampled track, device laps, HRR zones, route/effort cards; stale detail requests cannot replace newer selections. Original-index segment creation and authenticated export remain intact. Browser verification used only synthetic data.
- Integration fixes: route summaries originally omitted analysis version/warnings required by Swift; now preserved and fixture/live tests cover non-null routes. Long web tracks originally used the first 10,000 raw samples despite full-activity charts; now chart blocks supply the complete sampled extent. Fixed SVG marker visibility and suppressed irrelevant cycling GAP coverage text. Demo segment and effort IDs/timestamps now normalize consistently and regenerate byte-identically.
- Verification: **144 Python tests passed**, one known Starlette warning; Ruff lint/format **50 files**, Node syntax and whitespace checks passed. **9 Swift core tests passed with no skips**, **1 hosted Keychain + 2 UI tests passed**; simulator bundle `mobile/ios/DerivedData/Logs/Test/Test-Skrita-2026.12.09_07-17-05--0700.xcresult`. An initial Swift HTTP attempt failed while the synthetic server was stopped; passed after approved restart. Browser checked miles, chart selection/toggling and ranks with no reported console errors/warnings.
- Live reparse is complete: **2,030 active activities at 1.3.0, zero queued/running/failed jobs**. Read-only aggregate comparison: 2,022 eligible activities; moving-time 86.15%, filtered gain 95.22%, filtered loss 96.32%, distance 98.32% within existing tolerances. Full aggregate table and limits in VALIDATION. Private aggregate-only file `data/personal/comparison-live-2026-12-09.json`. No personal originals/derived records were changed by validation, no key read, no manual Garmin sync, no second personal worker. Context query spot check: 10 recent activities, mean 0.027 s/max 0.042 s, no identifiers printed.
- Demo server now **PID 94751, tool session 63147**, `data/training-demo`, port **8765**, `--no-garmin`; prior PID 41429/session 8214 stopped cleanly. The first restricted restart could not bind localhost; approved restart succeeded. Personal service has not yet been restarted for the new context endpoint in this checkpoint.
- Physical-device build succeeded using the existing certificate with signing identifiers kept in memory/private logs. Final fixture rebuild, installation and deployment follow this checkpoint; do not infer they have completed from the simulator tests.
- Scheduling request: the attempted one-time post-reset continuation was **not created** because automatic approval review itself hit the usage limit. No bypass or substitute scheduler was used. The user resumed manually on December 9; that original reset time has passed.
- ROADMAP item 7 remains in progress for derived lap sensor/GAP calculations; current contexts are current-library rankings, not a historical-achievement timeline. Cross-endpoint detail/chart/context reads are separate snapshots and may require refresh after concurrent edits. See ROADMAP for the ordered continuation; preserve the sole managed personal worker and the untouched ignored root `key` file.


### Checkpoint — activity context deployed and installed (2026-12-09)

- Final deterministic fixtures passed the 9-test Swift suite with zero skips. Rebuilt the signed physical app and installed it successfully, preserving its existing data/Keychain. Launch again failed because the iPhone was locked; physical UI/HTTPS verification remains open. Private device metadata/install/launch logs are ignored under `data/item7-device`; build logs remain under `data/item6-device`. No identifiers or signing team were written into project configuration.
- Reinstalled the existing personal login service with its complete argument list preserved byte-for-byte (token file, allowed host, library and port **8766**). New observed PID **95408**. Authenticated localhost checks passed for context capability, bounded effort results and route summary contract. Port 443 and all Tailscale settings were untouched. No rebuild/reparse was needed for these query/presentation changes.
- Public-file audit checked **22 changed/new files** against the actual private host, signing team and device identifiers: no matches. Personal/device data, backups and root `key` remain ignored. Required checks are green; no active build/deployment commands or subagent tasks remain. Only synthetic demo **PID 94751/session 63147** and the managed personal service are intentionally running.
- All implementation, contract fixtures, tests and documentation are included in this activity-context checkpoint; see Git history for the commit. Original scheduled continuation was never created; the current user-triggered continuation handled the pending work. ROADMAP remains the sole ordered plan.


### Checkpoint — lap stats, list search and Home cards deployed (2026-12-09)

- Committed the previous session's uncommitted work as `28e6c4e`: activity-card map previews (`/preview`, `activity_preview`), on-demand derived lap statistics (`/lap-stats`, lap method 1.0.0, `activity_lap_stats`), and the approved dark/green app icon.
- **Item 8 done** (`c4044fe`): `GET /api/activities/search` (`activity_search`) with keyword, sport and timezone-aware date filters, opaque keyset cursor, total and per-sport counts from one read snapshot; `pr_count` on list items, i.e. efforts currently ranked first (the `/api/records` ordering), documented as a current-library count. iPhone search, filters, infinite scroll and trophy counts; web keyword box, sport picker and Load more. Device name not stored in canonical activities (needs a parser change and reparse); place names, tags and photo card images remain.
- **Item 9 done** (merge `1e59f0c`): `GET /api/home` and `GET /api/progress` (`home_cards`), methods in ALGORITHMS § Home cards. iPhone tabs are now Home · Activities · Training · Settings; Records and Segments open from Home. Compare-range overlay, offline Home cache, web Home, predictions and the data-sources card remain.
- **Live-library finding:** the personal library has **no heart-rate profile configured**, so training load, the Relative-Effort-style weekly band, HRR zones and fitness are empty there (`band_reason: no_scored_activities`). The owner needs to set resting/maximum HR (docs/TRAINING.md).
- **Service priority** (`1a2905f`): the LaunchAgent used `ProcessType = Background`, which macOS throttles. `/api/home` took 1–4 s on the live library vs 0.12 s for the same code on a copy. Now `Standard`: Home 0.12 s, search 0.035 s, measured on localhost.
- Deployment: service reinstalled three times this session with `ProgramArguments` verified byte-identical each time (port 8766, token file, allowed host); Tailscale and port 443 untouched. Synthetic demo server restarted on merged code at 8765 (`data/training-demo`, `--no-garmin`).
- Verification at `1a2905f`: **195 Python tests** passed (1 known Starlette warning); Ruff lint/format clean; Node syntax and whitespace clean; **19 Swift tests, 0 skipped** against the synthetic server; simulator **1 Keychain + 3 UI tests passed** on the merged app. Public-file audit of each commit found no private host, signing team or device/simulator identifiers.
- iPhone: `28e6c4e` was installed (launch blocked: phone locked). The final signed build at `1a2905f` succeeded but the phone was `unavailable`, so install is pending; a background retry installs it when the phone reappears. Private logs stay under the ignored `data/item6-device` and `data/item7-device`.
- No manual Garmin sync, no Garmin key read, root `key` file untouched, `data/personal` only read (timings used a temporary copy, since deleted). The merged item-9 worktree was removed; `.claude/worktrees/` is git-ignored.
- Next in ROADMAP: item 10 (photos), then item 11 (training log/calendar).


### Readiness inspection — December 9, 2026

- Read-only code/deployment inspection requested by owner; no deployment, migration, photo deletion or personal-library writes performed. HEAD is `e21ff81` (last implementation checkpoint `1a2905f`); current working tree contains additional uncommitted photo support and migration 010. These are distinct review candidates.
- Current checkout: 203 Python tests passed, one known Starlette warning; Ruff lint/format clean (62 files). Swift package: 24 tests executed, 3 live-network tests skipped, zero failures. This does not establish a fresh signed-device or simulator pass for the pending photo UI.
- Authenticated localhost service advertises activity previews/lap statistics/search/Home, but no photos; personal schema is migration 009 and no unfinished/failed jobs were present. Existing handoff records successful signed build at 1a2905f with installation pending device availability; latest physical install/runtime was not reverified here. Older device build logs include errSecInternalComponent and must not supersede the newer successful-build checkpoint.
- Independent review found photo cleanup unlinks files before its SQLite transaction commits (photo_store.py _collect); failure can restore database blob rows whose files are already gone. Online backup snapshots DB before copying photo files; concurrent deletion/replacement can remove a snapshot-referenced file and fail the backup. Fix/reproduce these failure and concurrency cases before deploying photo support. No assertion of existing personal-data loss.
- Assessment: committed pre-photo build is a reasonable private user-review candidate, pending actual install and authenticated phone connection check. Current photo working tree is not deployment-ready. Existing HR-profile configuration gap still limits review of training cards.

### Development continuation — December 9, 2026: photo safety and native integration

- Continued the existing uncommitted photo implementation from HEAD `e21ff81`; preserved all prior work. Delegated backend storage/backup safety and native photo correctness/validation as separate owned workstreams. No personal-library writes, migration, Garmin sync, service restart, signing change, device install or Git publication performed in this continuation.
- Fixed the two readiness blockers: photo cleanup commits blob-row removals before physical unlink; shared/exclusive OS file locks coordinate backups, reads, uploads and cleanup across processes. Backups acquire their shared pin before the SQLite snapshot and hold it through copying. A commit failure preserves files; an unlink failure leaves unreferenced files rather than database references to missing files. `.photo-blobs.lock` must remain in place. Photo mutations can wait during backup copying. Diagnostics now also holds a shared pin to avoid false missing-photo reports during deletion.
- Added deterministic commit/unlink failure and real subprocess race tests: backup versus delete/replacement, byte read versus deletion, re-upload during the post-commit/pre-unlink interval. Added authenticated photo endpoint tests for missing/wrong tokens, write header, cross-origin denial and private response headers.
- Native corrections: photo requests/cache entries are fenced by connection generation and preview epoch; clearing connection/preview state clears photo images. Upload batches preserve their starting generation and check it before each request/retry, preventing remaining derivative uploads after switching libraries. Cancellation stops retries. Added regressions for generation change after original upload and retry cancellation.
- Verification so far: full existing Python suite **204 passed**, then newly added safety suite plus photo API tests **15 passed** (six new safety cases plus nine photo cases); one known Starlette deprecation warning. Ruff lint and format **63 files** clean; JS syntax and diff whitespace clean. Synthetic mobile fixtures regenerated successfully. Native **26 Swift tests passed, zero skipped**, including live photo upload/metadata validation/delete against isolated synthetic port 8777. Final simulator results are recorded below when complete.
- Documentation now distinguishes implemented native photo controls from missing web/Garmin media support and physical-phone validation. Cards retain the explicitly requested map/track with a cover thumbnail/count badge. Corrected stale mobile README deployment statements. ROADMAP item 10 remains in progress until deployment/physical-picker review; no method versions changed (photos do not affect calculations).
- Final native build: simulator build passed after generation fencing and a 64 MiB decoded-image cache cost limit. Hosted Keychain test passed. The full simulator UI run failed Home→Progress navigation, demo photo-badge lookup and progressive paging. Captured hierarchy proves the badge was rendered as “3 photos” but its identifier was overwritten by the enclosing map's identifier; moved the map identifier before overlay composition. This fix builds but its targeted UI rerun did not finish (runner alive with no completed result for several minutes; interrupted). Home navigation/paging causes remain unresolved; **do not report a green simulator UI suite or deployment readiness**. Initial result bundle: `/tmp/skrita-photo-derived/Logs/Test/Test-Skrita-2026.12.10_08-33-17--0700.xcresult`; final clean build artifacts: `/tmp/skrita-photo-final` (host timestamps differ from client-facing date).
- Isolated synthetic server at `127.0.0.1:8777`, PID 23646/tool session 17488, was stopped cleanly after tests. Its disposable synthetic library remains `/private/tmp/skrita-photo-validation`. Existing port 8765 demo and port 8766 personal service were not restarted or changed. This continuation leaves the photo changes uncommitted, with migration 010 not applied to the personal library. Resume item 10 by resolving targeted simulator UI failures, then perform signed build/install and physical picker/upload review; see ROADMAP, the sole ordered plan.

### Persistent roadmap continuation — December 9, 2026

- Owner explicitly requested continuous work until plan completion, human review or a concrete blocker, with docs and Git kept current. Created photo checkpoint commit `e57f18c` with documented UI limitations, after staged whitespace/sensitive-pattern checks. No personal data or secrets were staged.
- Added roadmap item 11 foundation: `TrainingLogService` and `training_log` capability, `/api/training/log` and `/api/training/calendar`; native Training → Training log and calendar. Stored-only read snapshot, effective sport filters, whole-activity local start date, Monday weeks, leap-year calendar, bounded activity lists with complete totals, missing-value counts, moving→elapsed fallback and current-library PR counts. Native week bubbles and year month/day bars have month/year selection, sport filters, cancellation/connection fencing and honest unavailable states for demo/older servers. No offline calendar or tag model; direct activity navigation from bubbles remains a refinement.
- Root integrated API validation (years 2–9998, month 1–12, day limits 1–100, invalid timezone 422) and generated Xcode project. Separate backend/native workers owned new modules/tests; root owned API, integration, docs and commits. No parser/calculation/matching version changes or migrations beyond pending photo 010.
- Verification: **211 Python tests passed**, followed by **10 focused training service/API cases** (nine new service cases plus already-counted API case). Coverage includes DST spring/fall, leap/year bounds, adjacent-month/full-week totals, null vs zero, bounded lists, exclusions/ties/cross-year PRs and concurrent snapshot reads. **28 Swift tests passed with zero skips**, including live photo and calendar contracts against synthetic localhost8777. Ruff lint/format **66 files** clean, diff whitespace clean. Integrated simulator build and UI outcome will follow below.
- Simulator diagnosis: CoreSimulator IPC service died while launching the dedicated synthetic test device. Restart/bootstatus succeeded, but targeted UI execution remained slow and Activities navigation failed before the photo screen. No physical-phone behavior is inferred from this result. Logs `/tmp/skrita-photo-target.log`, `/tmp/skrita-photo-reboot.log`, `/tmp/skrita-xcode-sample.txt`; further test diagnosis remains in progress at this checkpoint.

### Integrated iPhone compile — December 10, 2026

- Calendar implementation committed as `818733d`. The first combined simulator build exposed a SwiftUI type-check timeout, followed by an invalid Section header/footer initializer once that expression was simplified. Extracted a typed daily-bar helper and corrected the Section initializer; the final generic iOS Simulator build **passed (exit 0)**. Log `/private/tmp/skrita-calendar-build.log`, artifacts `/private/tmp/skrita-calendar-build`. These are app compile fixes, not calculation changes.
- A targeted photo UI retry now waits for the fictional Home card before tapping Activities and asserts that the tab becomes selected. This is intended to distinguish launch readiness from a real navigation failure; no passing UI result is claimed yet.
- Root resumed the targeted photo UI test after the delegated iPhone worker hit its usage limit. With the new Home-readiness wait, Activities selection and the “3 photos” badge assertions passed; failure moved to the map accessibility identifier (`SkritaUITests.swift:171`). This supersedes the earlier claim that tab navigation necessarily remains broken in the app. Wrapped the map in its own accessibility element before applying the photo badge overlay; targeted rerun pending. Test log `/private/tmp/skrita-photo-readiness.log`; map-wrapper rerun log `/private/tmp/skrita-photo-accessibility.log`.
- Pushed photo/calendar/build checkpoints through `cdc671c` to `origin/main`. No personal server restart, schema migration or physical-phone install has occurred. The isolated 8777 synthetic server stopped during the turn transition and a later connection check was refused; no synthetic server is intentionally left running by this continuation.


### Matching evaluation foundation — December 10, 2026

- Added `scripts/evaluate_matching.py`, `tests/test_matching_evaluation.py` and `docs/MATCHING_REVIEW.md`. The evaluator compares independent JSON labels with complete stored results, optionally exported from an explicitly selected database via SQLite read-only mode. It never runs the matcher or reads GPS/credentials. Activity stream hashes and definition IDs pin review provenance; tuning and holdout, uncertain cases, rank/eligibility and timing uncertainty stay separate.
- One-to-one traversal pairing measures precision, clean recall, eligible recall, lap counts, false eligible results and false PRs; route pairs have separate confusion counts. Empty/missing evidence remains incomplete; even a sample threshold pass never establishes real-data Gate 3 automatically. Output is exclusive-create to preserve prior labels/reports.
- Root reviewed the implementation/docs and reran **24 evaluator + existing matching tests**, all passed; global Ruff lint/format **68 files** and whitespace checks passed. No personal recordings or labels were read. Roadmap item 12 is explicitly blocked on independent human labels/representative holdout review; no fabricated labels or real-data accuracy claims.
- Final targeted photo UI test **passed** after the launch-readiness and separate map accessibility-element fixes: 1 test, zero failures, 100.996 s. It exercised the Activities card map/badge, photo carousel, full-screen viewer/swiping and return navigation. Result `/tmp/skrita-calendar-build/Logs/Test/Test-Skrita-2026.12.10_17-52-46--0700.xcresult`; log `/private/tmp/skrita-photo-accessibility.log`. The map remains visible alongside the photo badge. Earlier failed map lookup is resolved.
- Full simulator suite is now running against isolated synthetic port 8777 (PID84179/tool session93418) with the same readiness wait added to the paging test; test session35175, log `/private/tmp/skrita-integrated-ui.log`. No conclusions about the full suite or physical phone yet.

### Repository prepared for visitors — December 15, 2026 (branch `showcase`)

- `README.md` is now for visitors. Operator detail moved to docs/OPERATIONS.md and the endpoint list to docs/API.md. This file, SPEC.md and RESEARCH.md moved from the repository root to docs/handoff/.
- The screenshots in `docs/images/` come only from the app's fictional demo (`--uitest-demo`).
- Removed one unused function (`geo.project_fraction`). Python 289 passed, Ruff clean, Swift core 40 run with 5 live-server tests skipped. App code is unchanged, so the simulator suite was not run.
- The owner chose the MIT license (`LICENSE`).
- The commits made since the previous push were combined into one before publishing, so some commit IDs named in this log are not on GitHub.

### Pace, Garmin comparison, fitness scale — December 16, 2026

- **Pace zones and race predictions (roadmap 15).** Pace method 1.0.0: `pace.py`, `pace_store.py`, migration 015, capability `pace_analysis`, API, CLI `pace-settings` / `race-predictions`, web Pace tab and activity section, iPhone Training → Pace and activity section.
- **Garmin comparison finished (roadmap 3).** Parser 1.2.0 undoes a 65,535 s watch clock jump, but only where the file's own totals disprove it. Existing imports are not reparsed automatically; two in the live library need it.
- **Fitness scale.** Live zone weights multiplied by 0.58 with the owner's go-ahead. The code defaults stay 1–5.
- **Garmin edits and deletions (roadmap 16).** See the checkpoint at the end of this file.
- **Verification.** Python 346 passed, Ruff and JavaScript clean, Swift core passed. Simulator suite 9 of 10; `testDemoNavigation` failed on one dead tap, confirmed in the simulator log as the known fault (mobile/ios/README.md), and passed alone. Web Pace tab, activity section and the Garmin change buttons were used by hand on synthetic data. The upgrade was rehearsed on a restored copy of the library with no failed jobs.
- Not checked: Pace screens in dark mode or with large text.
- **Live.** Merged into local `main`, service restarted, migrations 014–015 applied, no failed jobs; `doctor` clean. Backup first: `backups/before-pace-2026-12-16` (git-ignored). The two clock-jump imports were reparsed and now match the device totals. New build installed on the iPhone 18 Pro.
- **First complete Garmin listing** ran on the live library: no deletions or edits, and four sport differences from 2019–2020 for the owner to decide.

### Power analysis, web photos, calendar navigation — December 15, 2026

**Where the code is: committed on branch `power-analysis` (worktree `.claude/worktrees/power-analysis`, from `0da7dc6`), not merged or pushed** (since merged; see Live deployment). Only this file changed in the main checkout. The login service runs from the main checkout, so merging there is effectively a deploy: web files are served immediately, and the next service restart applies migrations 011–013 and queues about 4,030 jobs. A rehearsal on a copy of the library took under five minutes with no failed jobs.

- **Corrections to earlier entries.** The final result of the December 10 full simulator suite was lost when a reboot cleared `/tmp`. That reboot also restarted the login service on current code, so **migration 010 is already applied to `data/personal`** and the committed photo/calendar code is live there (read-only check: no queued or failed jobs). Xcode is now 27.2 with iOS 26.5 and 27.2 simulator runtimes.
- **Power analysis (roadmap 13).** Power method 1.0.0: `power.py`, `power_store.py`, migration 011, capability `power_analysis`, API, CLI `power-settings` / `power-curve`, web Power tab and activity section, iPhone Training → Power curve and FTP and activity section. FTP is dated and separate for cycling and running; estimates are never applied. Methods: docs/ALGORITHMS.md. Comparison with Garmin on the restored validation copy, aggregates only: docs/VALIDATION.md.
- **Web photos (roadmap 10).** View, add, order, cover, delete. Not checked: Safari with HEIC, the 401 prompt, mobile width, size limits, and the rollback path after a failed re-upload. Web uploads send no captured time.
- **Training calendar (roadmap 11).** Bubbles open their activity. Fixed: empty parts of month tiles ignored taps; Friday–Sunday were scrolled off-screen in the weekly view; the number pad stayed open after Go. Not checked: days with more activities than the limit, and bubbles whose activity is not in the snapshot. Bubble labels use a fixed 9 pt font that ignores Dynamic Type.
- **Verification.** Python 258 passed (one known Starlette warning); Ruff, JavaScript syntax and whitespace clean. Swift core 32 passed with live synthetic contracts. Full simulator suite 8 of 8 passed (iOS 26.5, fresh synthetic library, port 8777), including new calendar and power tests. After a later chart-axis fix, only the power UI test was rerun; it passed. Power screens reviewed in light and dark.
- **Intermittent photo UI test: a simulator fault, not an app bug.** In all five failures examined, the simulator log shows it lost exactly the tap that did nothing. Signature and run procedure: mobile/ios/README.md. Code unchanged; no retries added. Not tested: a data refresh landing exactly while a menu opens.

### First phone feedback — December 15, 2026 (night)

- The owner's iPhone 18 Pro is connected to the live library; adding and deleting a photo works on the device.
- **Units.** Imperial is now the default, with a choice in iPhone Settings and a Units menu in the web app. Display only; see docs/MOBILE.md § Units.
- **Map with photos.** Adding a photo used to put the map in a carousel that blocked dragging and zoomed out to the continent. Photos now sit in a row below the map; zoom and dragging survived adding a photo in the simulator.
- **Track breaks.** The detail map cut the line whenever a sensor value came or went. It now breaks only at missing positions or real recording gaps (iPhone and web).
- **Verification.** Python 289 passed, Ruff clean, Swift core 40 passed, full simulator suite 9 of 9. Adding units first broke tab switching; the suite caught it before release.
- **Names.** The owner wants generated names such as "alpine_skiing activity" left as they are.
- **Training chart.** Date axis, and touch-and-hold then slide to read a day. Full simulator suite 9 of 9; the slide itself was checked by hand in the simulator.
- **Fitness scale.** The owner finds Skrita's fitness high. Loads correlate 0.97 with Strava's Relative Effort but total 1.72 times as much (docs/VALIDATION.md). Rescaling the zone weights by 0.58 would match on average. Applied December 16.

### Live deployment — December 15, 2026 (evening)

- **Live.** The owner approved going live. `power-analysis` is merged into `main` (not pushed) and the login service was restarted on it. Migrations 011–013 applied; every queued job succeeded in under three minutes.
- **Settings applied.** `skrita physiology --apply --auto` with the owner-approved maximum heart rate. No earlier training or power settings existed. All activities were recalculated; FTP and resting heart rate now update by themselves.
- **Checks.** Backup taken and verified first: `backups/before-power-2026-12-15` (git-ignored). `doctor` reports no errors or failed jobs, the Garmin check after the restart succeeded, and the Garmin archive backfill has started.
- **Open.** The iPhone build with card spacing is now installed on the iPhone 18 Pro. Owner tests are outstanding. A numeric comparison with Strava's Fitness & Freshness was requested and waits for the owner to sign in to Strava in the app's browser pane.
- **Time zone.** The live training plan now uses `America/Denver` (was UTC) at the owner's request; all activities were recalculated with no failed jobs.
- This supersedes "not merged" and "not applied" in the entries below.

### Garmin physiology, full data archive, phone build — December 15, 2026

- **Profiles from Garmin.** `skrita physiology [--max-hr N] [--apply] [--auto]`: cycling and running FTP from the values the watch stored in each FIT file, and monthly resting heart rate from Garmin's daily values. Migration 012. Rules: docs/ALGORITHMS.md § Profiles from Garmin. Tested on a copy of the library; **not applied to the live library**.
- **FTP caution.** The watch's FTP and the estimates from recordings (95% of best 20 minutes; a critical-power fit over 3–20 minutes) disagree for recent rides. Neither is confirmed; a 20-minute test would settle it.
- **Maximum heart rate.** Garmin's automatic value follows sensor spikes. Pass the owner's own estimate to `--max-hr`.
- **Everything Garmin reports (roadmap 14, owner request).** Migration 013 and `garmin_archive.py` store every documented Personal API data set unmodified; contract in docs/GARMIN.md. Testing at four requests per second triggered a 429 after about 100 requests, which also blocked token requests for a few minutes; the live service's next check succeeded. The pace is now 30 requests per check, two seconds apart; one such batch succeeded. The backfill starts only after the merge.
- **iPhone.** Activity cards are separated. A build with power, photos and calendar was installed and launched on the iPhone 18 Pro; the later build with card spacing is signed and waiting for the phone to be reachable. Power screens need the merged server.
- **Verification.** Python 276 passed, Swift core 32 passed, full simulator suite 8 of 8 passed on the final app code; Ruff clean.
- **Next.** Owner testing and merge, then `skrita physiology --apply --auto` on the live library; review the archived data and choose screens; roadmap 15 (pace zones). Human labels are still needed for roadmap 12.
- The live library was only read, the service was not restarted, and nothing was pushed. Test servers, simulators and the library copy are gone.

### Checkpoint — Garmin edit/deletion reconciliation (roadmap 16)

- Migration 014 adds `provider_changes` and `sync_state.last_change_listing`. `src/skrita/garmin_changes.py` holds the comparison rules and the store; `sync.py` calls it. Skrita only reports `deleted`, `sport` and `edited` differences; the owner accepts or ignores each (web Settings, `skrita garmin changes`, `/api/garmin/changes`). Contract and safety limits: docs/GARMIN.md.
- A complete read of Garmin's list runs weekly (and with `garmin sync --full`), two seconds between pages, list pages only. Failures never fail the activity sync.

### Display names, sport charts and route discovery — December 19, 2026

* **Live with owner approval.** The signed Debug build was installed on the paired iPhone 18 Pro and its bundle was checked in the device app inventory. The personal login service was reinstalled with exactly its existing configuration (port 8766, PID 80037 at verification). No migration, reparse or bulk recalculation. The pre-deployment backup in ignored `backups/before-display-names-2026-12-19` passed verification. Authenticated read-only requests confirmed the new features, current scan, speed/elevation samples and pinned editor endpoints for cycling, alpine and cross-country skiing. Database integrity was OK, with zero foreign key errors, pending analyses or failed jobs. No activity was renamed or segment created in the personal library. Phone gestures and the physical end-to-end editing experience await owner feedback.
* **Renaming.** Activity → ••• → Rename activity. Edit history provides the optimistic revision. Classification still uses the existing calculation revision. Labels update search and cached summaries without touching archived recordings, track exports, matches, job state or rank values. The old generated titles remain until the owner changes them. Sport changes still invalidate analysis. See API and ARCHITECTURE.
* **iPhone.** A pine and mint Home card, compact filters, full-width feed tracks, chart-linked detail maps with satellite and fit controls, clearer Training totals and weekly-at-most local anniversaries. Activity plots precede splits. Elevation auto-ranges in display units. Skiing and riding default to speed. Descent takes priority on alpine days. Speed can include lifts. See MOBILE and ALGORITHMS. The private display/coverage report is under ignored `data/reports/`.
* **Discovery.** The owner requested analysis of the entire library. A local scan produced provisional suggestions without saving segments. The first pass could choose a nearby parallel outlier. Median endpoint selection corrected the synthetic counterexample, and the scan was rerun. Home → Explore routes and segments opens suggestions and whole-route groups, month distributions and outings. The manual editor uses original sample indices, preserves pinned endpoints and checks the sport and stream before saving. Existing matching method unchanged. The shortlist is heuristic and excludes some repeats. Gate 3 remains unverified. See ROADMAP items 12 and 19–21 and OPERATIONS for rescans.
* **Verification.** Final Python suite 355 passed with the known Starlette warning. Ruff lint and formatting passed for 87 files. Swift package 52 passed with the synthetic HTTP contracts, zero skipped. Before the additional route and sport chart work, the simulator suite passed 1 hosted and 11 UI tests, plus 3 targeted dark mode tests on a separate simulator. After integration, the navigation/auto-range/speed and discovery/manual creation UI tests passed on a fresh synthetic server. The synthetic background scan completed and produced two candidates. The complete simulator suite was not repeated after those additions. Simulator screens were inspected. Both test simulators are shut down and the four temporary demo servers are stopped. Changes are local and uncommitted.

### Backcountry cards and Your results — December 19, 2026

* Pushed the previously installed source and the six preceding local commits as requested. Baseline checkpoint `b45dace`. The following work is a separate release.
* The Garmin activity type and FIT sub-sport both identify backcountry skiing. Stored summary types now inform a presentation-only feed field for alpine activities. Cards show the climb. Grouping, original titles and records stay unchanged. Direct file imports without a provider summary still have the broader feed classification.
* Saved and suggested segment hits appear above activity charts. Your results includes a map, effort timeline, sortable attempts, individual profiles and comparisons to a top-three effort. Discovery 1.1 checks entire voting activities to retain repeat laps, with its own private report file. The existing sketches and old report remain usable for rollback. A fresh scan finished. No personal segment creation, record edits, matching change, migration or reparse.
* Verification before install: 361 Python tests passed with the known Starlette warning, 90 files clean with Ruff lint/format, 54 Swift tests passed including synthetic HTTP contracts. The first targeted simulator run missed the saved hit because of inherited identifiers. Removed the parent identifiers and the rerun passed including the comparison picker and opening a suggestion. Signed device build compiled. Synthetic simulator server on 8794 with Garmin disabled. Eight active profiles were also read and verified locally. Verified backup under ignored `backups/before-segment-results-2026-12-19` (5,272 files). Device install and subsequent audit recorded separately.

### Garmin archive review and iPhone deployment — December 20, 2026

* **Release order.** Pushed the prior state at `b45dace`, then committed and pushed the backcountry and segment fixes as `7eed888`. Restarted the personal service, checked the authenticated segment profile and installed and verified that signed Debug build on the paired iPhone 18 Pro before beginning the broader review. The earlier verified backup remains available. The owner also approved installing the tested overhaul.
* **Audit.** Read the complete local FIT and TCX collection, Garmin listings, activity details and stored payloads across all 25 configured datasets. FIT record-field presence uses a sample of at most 200 records per file. All FIT session, lap, sport and device messages were checked. Counts and coverage limits are in the private audit and JSON inventory under ignored `data/reports/`. The current activity details were complete, with gaps in daily history. No extra Garmin retrieval batch, bulk recategorization, record edits, migrations or reprocessing. The older motorcycling key is now reportable when the next full listing runs. The owner decides how to handle differences in web Settings.
* **Changes.** Garmin sport filters and activity measurements, on-demand terrain legs and 28-day trends (both 1.0.0), compact feed, accessible training log and archive status. The activity elevation filter was extracted without changing stored calculation semantics. The archive preserves the last payload on an empty refresh and retries individual server errors sooner. See GARMIN, API, ALGORITHMS, MOBILE and ROADMAP items 12, 14 and 23. Terrain estimates are independent of the recorded watch mode. Sensor fields and days can be absent.
* **Verification.** Python suite 369 passed with the existing Starlette warning. Ruff lint and format passed for the repository (116 files formatted). Swift package 57 passed including the synthetic HTTP contracts. Six distinct targeted simulator tests passed across three runs covering personal segment comparisons and suggestions, Garmin trends and layout, navigation and charts, search and reconnect, training calendar and a dedicated backcountry tour. The Garmin layout check passed again after fixing a clipped date and simplifying the single-climb view. Inspected synthetic screens. Full UI suite and hands-on testing on the owner's phone remain unverified.
* **Live.** Signed overhaul build succeeded and was installed on the paired iPhone 18 Pro on December 20. Confirmed the bundle in device inventory. Restarted `local.skrita.server` with its existing configuration on port 8766. Authenticated checks confirmed backcountry climb and terrain data, trail, mountain bike and resort details, all seven trend series, archive coverage, current discovery report and segment context, history and profile. No pending or failed jobs. SQLite quick check passed with no foreign key errors. The two temporary test servers on 8794 and 8795 and the dedicated simulator are stopped. The regular service remains running. No changes to the user's separate demo service.

### Automatic FIT titles and identifiable iPhone build — December 20, 2026

* The owner still saw an alpine label. The earlier build put the subtype in the subtitle while showing the FIT parser placeholder as the large heading. Its synthetic GPX tour had a custom name and missed this case. The tour fixture now encodes a fictional FIT session with a broad alpine sport and a backcountry subtype.
* Activity summaries and detail include an automatic FIT title and an explicit override flag. The iPhone and web use the subtype for unnamed FIT activities. Name searches match the displayed title. Custom names win even when identical to the placeholder. The rename screen can restore the automatic title. GPX/TCX names, stored source values, record classes and exports stay intact. No migration, reparse or personal edits. Settings shows the app version and build. Cached rows from older builds need one successful refresh.
* Verification passed with 370 Python tests (existing Starlette warning), 58 Swift tests including HTTP contracts, Ruff lint and formatting across 116 files, JavaScript syntax and two targeted simulator UI tests for the unnamed tour and map/rename/restore. Inspected the synthetic feed screenshot. The broad test suite was not rerun on the simulator.
* Restarted the existing service on 8766. Authenticated list, keyword search and detail checks confirmed the corrected title, original placeholder and no override. Also checked terrain, sport-specific details, Garmin trends, archive status, segment history and profile. No pending or failed jobs. Signed Debug Skrita 1.1 build 2 was installed on the paired iPhone 18 Pro. Device inventory returned both version and build. The phone screen itself was not inspected. The two synthetic servers on 8794 and 8795 and the dedicated simulator are stopped. The personal service remains running.

### Scrolling Garmin trends — December 20, 2026

* Replaced the measurement picker with seven cards sharing the same 28-day window. Tap a bar to highlight the day across cards. Missing metrics show an empty state. No API, data or calculation changes.
* The focused Garmin trends Python test passed, and Ruff lint and formatting passed. Fixed a missing screenshot helper in the UI test and reran successfully. The simulator checked the picker was absent, switched periods and scrolled to Overnight HRV. Reviewed synthetic screenshots including missing sleep and HRV. Shared day selection was not gesture-tested. Signed build succeeded. Installed Skrita 1.1 build 3 on the paired iPhone 18 Pro and verified its version in the device inventory. The test simulator and synthetic server on 8794 are stopped. The personal service was left running without restart.
