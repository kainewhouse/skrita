# Skrita initial specification

Status: Product target v0.1 · December 5, 2026. Foundation implementation began December 6; see [PROGRESS.md](PROGRESS.md) and [README.md](../../README.md) for actual behavior and remaining gates.

Build a private application that automatically imports Garmin activities, reports useful statistics, and compares personal performance over time and on selected segments. Keep the Garmin recording workflow and eliminate the need for a Strava subscription for these functions.

The [feasibility research](RESEARCH.md) documents current subscriber features, integration evidence, alternatives, and limitations. This specification describes proposed behavior, not an implemented application.

## Scope and assumptions

Confirmed requirements are automatic Garmin Connect ingestion, activity tracking and statistics, segment analysis, and no social feed.

The initial design assumes one user, post-activity analysis, and comparisons against the user's own history. The priority sports, Garmin devices, importance of community rankings, and preferred phone/desktop experience remain open. Running, cycling, walking, and hiking are candidate profiles, not confirmed requirements. Preserve other activity types without promising specialized analysis for them.

The application must work without a paid Strava account or a Strava API connection. Existing Garmin-to-Strava syncing can continue independently during evaluation.

## First release

| Priority | Capability | Required outcome |
| --- | --- | --- |
| P0 | Automatic ingestion | After a normal Garmin sync, new activities appear without downloading or uploading a file manually. |
| P0 | Historical import | Import supported original files in batches, with visible failures and no duplicate activities. |
| P0 | Activity analysis | Show map, distance, time, elevation, available sensor statistics, laps, splits, and interactive graphs. |
| P0 | Personal segments | Define a segment from a recording, match history and future activities, and show all personal efforts and PRs. |
| P0 | Progress | Filter by sport and date; compare weekly, monthly, annual, and custom-period totals. |
| P0 | Data ownership | Retain originals, export derived tables, and back up and restore the complete library. |
| P1 | Training analysis | Time in zones, a documented effort score, load trends, and power-duration curves where inputs exist. |
| P1 | Records and route comparisons | Best distance/duration efforts, yearly comparisons, and repeated-route performance. |
| P2 | Optional extensions | Segment suggestions, personal heatmap, grade-adjusted running pace, goals, and weather context. |

Community leaderboards, scraping segment catalogs, on-device Live Segments, a phone GPS recorder, social features, coaching plans, and AI summaries are outside the first release. Specialized swimming, skiing, and strength statistics should be prioritized only after the activity mix is confirmed.

## Import and synchronization

Use Garmin's documented Personal API as the preferred integration. Its advertised activity delivery is JSON/FIT through polling. Account access and endpoint behavior are an explicit feasibility gate. [Garmin overview](https://developer.garmin.com/gc-developer-program/overview/)

Run synchronization in a background service independently of an open browser. Initially target a configurable 15-minute polling interval, subject to verified API limits. The service must recover missed activities after sleep, offline periods, and restarts. Provide a manual Sync now action.

Store credentials in the operating-system credential store or an equivalent backend secret store. Never put keys in frontend code, source control, URLs, or logs. Show credential expiry and connection errors without exposing secrets. Users enter credentials through local settings, not chat.

The ingestion sequence is:

1. Discover recordings through verified paginated endpoints and persistent checkpoints.
2. Download and archive each original before deriving statistics.
3. Decode into a canonical activity, sensor samples, laps, and timer events.
4. Commit the import atomically; advance checkpoints only after successful persistence.
5. Calculate metrics and match segments through retryable background jobs.

Use provider/account/activity IDs and content hashes for duplicate detection. Similar timestamps and durations should identify possible duplicates for review, not silently merge distinct recordings. Handle repeated downloads, modified files, partial uploads, and multi-session FIT files. Retry temporary errors with bounded backoff and honor rate-limit instructions. Expired credentials require a clear reconnect state rather than endless retries.

Use a configurable overlap window plus periodic reconciliation if the API supports it. Do not assume a recent-activity list exposes every historical edit or deletion. A Garmin deletion should not silently destroy the local archive; local deletion must be explicit, and a tombstone must prevent automatic re-import.

Support original FIT first, with GPX and TCX imports as fallbacks. Do not invent missing heart rate, power, timestamps, or pause events. A coordinate-only GPX can define geometry but cannot yield timed efforts. Keep import provenance and per-file failure messages. The official [Garmin FIT SDK](https://developer.garmin.com/fit/get-the-sdk/) provides a Python decoder suitable for the initial prototype.

## Activity and statistical behavior

Keep source values alongside derived values. Every metric must identify its units, input source, method version, and data coverage where relevant. Missing data is unknown, not zero. Use SI units internally and configurable display units.

| Metric | Initial calculation policy |
| --- | --- |
| Elapsed time | Wall-clock time between activity boundaries, including pauses. |
| Timer time | Sum of intervals with the recording timer running when timer events are present. |
| Moving time | Separate estimate using a documented sport-specific method; label it and never substitute it silently for timer time. |
| Distance | Prefer a valid recorded distance stream; otherwise derive from GPS with a recorded method. Preserve the original total and flag resets or implausible jumps. |
| Average speed/pace | Name the time basis explicitly. Default activity summaries to timer-based values when available; segment rankings use elapsed time. |
| Elevation gain/loss | Preserve device totals; any recalculation must specify smoothing and elevation source. Missing altitude must not produce zero ascent. |
| Heart rate, cadence, power | Weight averages by valid sample duration. Distinguish measured zeros from dropouts. Record coverage and avoid interpolation across long gaps. |
| Splits and laps | Preserve device laps; derive distance splits only from usable distance/time streams. |
| Zones | Integrate valid time in non-overlapping, user-configured sport-specific zones. Store dated threshold history. |
| Best efforts | Search continuous valid distance/time or power windows; report elapsed time for distance records and duration-weighted averages for power records. |
| Period totals | Group using an explicit reporting timezone and week start; retain original timestamps and activity timezone/offset. |

Exclude suspect efforts from PRs until reviewed, while retaining their source activity. Allow a user to exclude or restore an effort without changing the raw recording. Keep assisted, indoor, and outdoor sport categories separate where comparisons would be misleading.

For P1 load analysis, start with a plainly named, versioned zone-weighted score: sum valid minutes in each configured heart-rate zone multiplied by documented weights. A duration-times-perceived-effort score is a separate series. Do not silently mix those units or label either score as Strava Relative Effort.

Fitness-style charts can use long- and short-term exponentially weighted averages of one consistent daily load series. Document the chosen time constants and initialization before implementing them. Distinguish known rest days from incomplete imports or activities lacking load data, and mark an incomplete-history warm-up period. These charts describe training trends; they do not establish medical readiness.

Exact agreement with Strava is not an acceptance requirement. Distance correction, smoothing, pause handling, elevation models, and proprietary algorithms can produce differences. Explain the chosen method instead of adjusting numbers merely to resemble Strava.

## Personal segments

### Definition and creation

Open a GPS activity, select start and finish points on its track or chart, preview the complete intervening path, and save a name and sport category. Store direction, reference geometry, endpoints, distance, elevation profile if present, provenance, and definition version.

A reverse traversal is a separate definition. Editing endpoints or geometry creates a new version and triggers a history rebuild; do not compare old and new geometry as if they were identical. Start with user-created segments. Imported route geometry is acceptable when supplied by the user and permitted for this use.

### Matching pipeline

1. Use bounding-box/spatial indexing to identify candidate segment/activity pairs.
2. Find possible start crossings and direction-consistent finish crossings, considering every traversal in an activity.
3. Check the intervening track against the complete reference path with ordered progress, spatial proximity, and reasonable distance agreement.
4. Reject shortcuts, opposite-direction travel, parallel-route ambiguity, incomplete traversals, and gaps that prevent reliable timing.
5. Estimate boundary crossing times between nearby valid samples. Keep interpolation bounds and quality diagnostics; do not manufacture subsecond precision from sparse GPS.
6. Persist each accepted effort once, with its definition version and matching algorithm version.

Endpoint proximity alone is insufficient. The matcher must handle loops, switchbacks, out-and-back routes, and multiple laps without choosing whichever pairing produces the fastest time. Prototype a monotonic path-alignment method; use real recordings to set tolerances rather than hard-coding one global GPS radius.

Rank by elapsed time including stops. For comparable displayed pace, use the reference segment distance and label that basis; retain the recorded traversal distance separately. Poor-quality matches should be visible for review and excluded from automatic PR awards. Show the matched track and reason for a rejection or uncertainty.

### Segment results

Show effort date, elapsed time, speed/pace, personal rank, delta from PR and previous effort, effort count, annual best, and a time-over-date chart. Include average heart rate, measured power, and cadence where data exists. Allow overlays of speed, elevation, and sensor streams against distance, plus a time-gap comparison between two efforts.

The initial segment library needs only the user's chosen locations. Historical backfilling runs locally against imported recordings. Neither a worldwide map of segments nor community performance data is required.

## Interface

Provide four main views: Overview, Activities, Segments, and Settings.

Overview shows period totals, trends, and selected comparisons. Activities provides search/filtering and a detail page with linked map/chart cursors. Segments contains a searchable library and personal effort history. Settings covers Garmin connection, imports, units, thresholds, backups, and exports.

Make the interface usable on desktop and a phone browser. Initial recording remains on Garmin. Display last successful sync, pending jobs, and actionable failures in a small status area. Missing sensors should remove or explain unavailable charts instead of filling them with zeroes.

## Proposed architecture

Start with a private web interface and a local backend on the Mac. An always-on host can run the same application later if prompt imports while the Mac sleeps become necessary.

```mermaid
flowchart LR
    G[Garmin Connect] --> I[Background importer]
    F[User activity files] --> I
    I --> R[Original file archive]
    R --> D[Decode and normalize]
    D --> S[Activity and stream storage]
    S --> M[Metrics and segment matching]
    M --> V[Private web interface]
    S --> B[Backup and export]
    R --> B
```

Proposed components are a TypeScript web interface, a Python service using [FastAPI](https://fastapi.tiangolo.com/), the Garmin FIT decoder, and SQLite for metadata and derived results. Use SQLite's [R-tree support](https://sqlite.org/rtree.html) for spatial candidate searches. Store high-volume sensor arrays in compressed per-activity files initially, with an explicit schema and atomic writes. Keep computation separate from web requests so imports and historical rebuilds can resume.

Use [Leaflet](https://leafletjs.com/) for track display with an appropriately licensed tile source. Select provider terms and costs before deployment; a mapping library does not include unrestricted map hosting. Calculations must work without map tiles.

Core records: Activity, SourceFile, SampleStream, Lap, Segment, SegmentVersion, SegmentEffort, MetricResult, ThresholdHistory, SyncState, and Job. Every derived record must trace to source inputs and calculation versions. Backups include the database, originals, stream files, segment definitions, and settings; credentials are handled separately.

Bind locally by default. Remote access requires authentication and encrypted transport. Keep personal recordings and secrets out of the repository and redact operational logs. No public sharing is included.

## Delivery gates and acceptance criteria

### Gate 1 — Prove the inputs

Verify Garmin Personal API access for the actual account, read its applicable terms, determine rate limits and history coverage, and download a recent FIT file. Obtain representative user recordings for the priority sports and at least a few repeated routes. Demonstrate a newly synced activity appearing automatically while the browser is closed. Record measured sync latency and what happens after the host wakes.

If direct access fails, document the blocker and test another supported automatic integration before declaring the sync requirement feasible for this account. File import alone is not a pass. No credentials or recordings have been supplied yet.

### Gate 2 — Useful activity library

Import a representative batch repeatedly without duplicates; recover from an interrupted import; correctly retain laps, pauses, timezones, and missing sensor data. Compare parsed values to original file summaries and explain calculated differences. Restore a backup into a clean installation and reproduce the library.

### Gate 3 — Trustworthy personal segments

Build a labeled set containing clean repeats, stops, noisy GPS, long gaps, nearby parallel trails, reverse traversals, loops, and multiple laps. For the first bounded test set, require no false PRs, correct lap counts, and at least 95% recall on manually labeled clean traversals. Tune against a separate validation subset rather than the same examples used to choose tolerances.

On synthetic crossings with known times, require timing error within one recording interval; on real tracks, show uncertainty rather than claiming ground-truth precision. Verify that pauses count, invalid efforts cannot win, deletions/exclusions update PRs, and segment-version edits rebuild affected results consistently.

### Gate 4 — Subscription replacement trial

Run alongside the current workflow for at least ten representative activities. All activities must arrive without manual file handling, chosen segment efforts must match reliably, and important statistics must be available with understandable methods. User confirmation of these outcomes, plus successful backup/restore, is the point to consider replacing the subscription.

Target common filtered views within two seconds on the chosen host after indexing, and incremental processing of a typical two-hour activity within one minute. These are initial performance targets to benchmark, not measured results. Establish realistic history-size and segment-count targets from the imported library before optimizing.

## Decisions to resolve before implementation

Confirmed December 6, 2026: **iPhone first**; configurable five-zone heart-rate-reserve load with weights 1–5 and 42-/7-day trend periods. The user authorized those defaults without providing personal maximum/resting HR values. Implementation details and input limitations are in [docs/TRAINING.md](../TRAINING.md).

- Which sports, Garmin devices, and sensors need first-class support?
- Are personal segment records sufficient, or are other athletes' Strava rankings essential?
- Which five to ten statistics or screens are used most often today?
- Is post-activity analysis sufficient, or is on-device live segment timing important?
- Is a Mac-hosted application with catch-up after sleep acceptable, or is continuous phone access required?
- How many years of history should be imported, and what original files are available?

The user subsequently authorized building the foundation before detailed sports/UI input. That work is underway; the initial parsers, calculation paths, persistence, and matching prototype do not depend on a live account. Gate 1 remains required before claiming automatic Garmin imports, and representative recordings remain required before treating matching accuracy as validated.
