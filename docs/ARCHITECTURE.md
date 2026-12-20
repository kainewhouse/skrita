# Architecture and extension contracts

## Boundaries

```text
Files / future Garmin provider
  → Library.submit
  → immutable original + imports/sources row + decode job
  → parser → canonical Activity JSON.gz
  → activity row + analyze job
  → metrics + best efforts + route membership + segment efforts
  → API / CLI / minimal static browser UI
```

`models.py` is the contract. Parsers have no database or HTTP dependencies. `analysis.py`, `geo.py`, and `matching.py` operate on canonical data. `library.py` coordinates persistence and derivation. `worker.py` executes jobs and scans an inbox. `providers/` handles external discovery/download only. `api.py` and `cli.py` are thin entry points.

## Repository map

| Area | Owning files |
| --- | --- |
| Canonical schema / configuration | `models.py`, `config.py` |
| Track export (GPX, TCX, KML, GeoJSON, CSV; pure functions) | `export.py` |
| User metadata and input revisions | `metadata.py`, `library.py` |
| FIT and XML decoding | `parsers/fit.py`, `parsers/xml.py`, `parsers/__init__.py` |
| Original and canonical blobs | `storage.py` |
| Schema/migrations and persistence | `db.py`, `migrations/*.sql`, `library.py` |
| Statistics and best efforts | `analysis.py` |
| Dated HR settings, zone load, daily trends | `training.py`, `training_store.py` |
| Whole routes / personal segments | `geo.py`, `matching.py` |
| Queue, recovery, inbox | `jobs.py`, `worker.py` |
| Provider contract / Garmin scaffold | `providers/base.py`, `providers/garmin.py` |
| API / CLI / demo | `api.py`, `cli.py`, `demo.py` |
| Portable snapshots | `backup.py` |
| Provisional UI | `static/` |
| Optional personal-server authentication | `access.py`, `api.py`, `cli.py` |

All module paths above are under `src/skrita/`.

The native iPhone client is separately owned by `mobile/ios/`; see [MOBILE.md](MOBILE.md). It consumes the API and caches derived results, keeping all parsing/calculation logic in this package.

## Storage and atomicity

The library root contains `library.sqlite3`, `originals/`, `streams/`, and `inbox/`. New directories are created with private permissions. Originals are stored by SHA-256 and extension. Canonical JSON is hashed uncompressed and stored with deterministic gzip compression; decompression verifies the hash before use.

Blob writes use a temporary file, file fsync, atomic rename, and directory fsync. Database references are committed only after blobs exist. A crash before the database commit may leave an orphan blob, which is harmless and intentionally not deleted automatically. Existing addressed blobs must match their expected content; corruption is never silently overwritten.

SQLite uses WAL, foreign keys, a busy timeout, and explicit `BEGIN IMMEDIATE` transactions. Migrations are ordered SQL files, tracked by `schema_migrations`, with the version checked inside the write lock. Add a new migration after deployment; do not edit applied migrations. Migration 001 creates the initial schema, 002 adds running-job reruns, 003 separates persistent reviews, 004 adds metadata/input revisions, 005 retains successful decode history (including a baseline of existing streams), and 006 creates stable library identity.

Activity identity is UUID5 of original hash and session index. A repeated import is idempotent across filenames/providers. This deliberately does not merge recordings merely because start times or distances are similar. The same recording re-encoded in different bytes can still appear twice; fuzzy duplicate review is future work.

Provider/account/external IDs have a unique source mapping. Different bytes for an existing external ID raise `SourceRevisionError`, leaving the current mapping untouched. The new bytes may remain as an unreferenced archive blob; no revision is silently promoted. Implement a source revision review/activation model before expecting edits to reconcile automatically.

## Jobs and recovery

Job kinds are `decode`, `analyze`, and `training`. Keys include source/stream hashes and relevant parser/analysis/matching versions; training keys also include metadata and settings revisions plus their independent method version. Queue claims are serialized, increment attempt count, and install a worker ID and five-minute lease. Heartbeats extend the lease during processing. Another worker can reclaim an expired lease. Completion/failure updates require the current worker ID; an old worker cannot finish another owner's job.

Processing is idempotent, and derived results are committed transactionally per activity. Heartbeats are not a distributed execution fencing system: very slow work that holds SQLite's write lock beyond the lease is an unresolved scaling concern. Prefer one processing worker for this personal deployment. Stop old API/workers before changing versions; mixed-version processes are unsupported.

Transient exceptions retry up to four attempts, with 5, 10, 20… second exponential delays capped at one hour. Invalid inputs fail immediately. Expired final-attempt jobs become failed, never permanently stuck running. Manual retry resets attempts. `worker --once` drains only immediately available jobs, not future retries.

If a rebuild is requested while an analysis job is running, `rerun_requested` causes it to queue again after completion. This closes the race where segment creation happens after analysis has written but before the worker marks the job finished.

An import marked `ready` has been decoded and scheduled for analysis; it does not imply its analysis job succeeded. Inspect activity `analysis` and job status separately. Operational errors are short and exclude source XML, coordinates, credentials, and HTTP response bodies. Unexpected failures can be reproduced by calling the underlying library method in a development/test environment for a traceback.

The inbox waits until a file is at least two seconds old, reads it with a byte cap, and rechecks size/mtime. It stores fingerprints to avoid re-reading successfully submitted unchanged files and refuses symlinks outside the inbox. A failed submission is retried even if the file has not changed; a temporary storage outage must not permanently strand it. Atomic rename of completed downloads remains the recommended producer contract. The scanner does not move or delete files.

## Versioning and rebuilds

- Canonical schema: `SCHEMA_VERSION` in `models.py`.
- Decoder semantics: `PARSER_VERSION` in `parsers/__init__.py`.
- Metrics/records: `ANALYSIS_VERSION` in `analysis.py`.
- Routes/segments: `MATCH_VERSION` in `matching.py`.
- Segment definitions: immutable integer versions in `segment_versions`.

Change the appropriate version when behavior changes. `rebuild` recalculates from existing canonical streams; `reparse --all` or `--import-hash` explicitly re-decodes originals. Re-import after a parser bump also schedules a new decode. Every successful decode records a `decode_runs` row and per-activity `canonical_revisions`; previous streams stay referenced and are included in backup/doctor. A changed canonical stream immediately invalidates old metrics, records, route memberships and segment matches before queuing replacement results. Failures keep the prior current stream/results and expose the failed decode job/import error.

Activity identity remains original hash + session index. Reparse refuses changed session-index sets or any multi-session boundary changes rather than attaching existing edits/reviews to an uncertain leg. Those cases need a future explicit mapping/review workflow. Single-session boundary improvements can advance the current stream normally. Uncommitted canonical blobs from rejected parses may remain harmless orphans outside backups.

Name/sport corrections live in `activity_overrides`; append-only `activity_edits` records complete override state for each user revision. The canonical `Activity` still represents decoded source data. API metadata separates source, overrides and effective values. Missing PATCH fields are unchanged, null clears, and `expected_revision` prevents concurrent lost edits. Reparse updates source-derived metadata while preserving explicit overrides and tombstones.

The latest `activity_edits.revision` is the optimistic edit revision exposed by metadata, activity detail and CLI exports. `activities.metadata_revision` is the calculation fence, advanced only for sport override changes. A name-only edit keeps this fence and stored results intact, including results being calculated concurrently. Calculation provenance retains that fence rather than claiming a later name edit was a calculation input.

Calculations receive the source name and effective sport. Sport edits invalidate derived rows immediately and enqueue a job keyed by stream, algorithm versions and metadata revision. A worker commits only if the stream/revision still matches its input snapshot and the activity is not deleted. `analysis_input_json` records that provenance. Manual exclusion reviews remain independent. Segment creation also rechecks its input snapshot; existing definitions retain their original category even if their reference activity is reclassified.

Personal records are SQL rankings over eligible, non-excluded efforts from non-deleted activities. They are not a separate mutable PR cache, so deletions/exclusions immediately change rankings. Review decisions live in `record_reviews` and `segment_reviews`, independently of recalculated rows. Best-effort exclusions persist by activity/kind/target. Segment reviews retain definition/activity/time bounds; recalculation reapplies exclusions to intervals overlapping at least 80% of the shorter traversal, preserving decisions through modest boundary shifts. Restoring an effort updates overlapping review decisions too. New segment definitions have separate review scope. Complex lap split/merge migrations still need explicit validation.

Route groups are based on the first matching reference geometry, not transitive clustering; identity can depend on import order. New route IDs include effective sport, geometry hash and matching version, preventing sport corrections or parser geometry changes from reusing an incompatible old reference. Existing route references survive deletion and calculation rebuilds. Long-term route merge/split/version migration is future work. Matching stores method versions but recalculation does not preserve every historical computed result. Originals and retained canonical files allow reproduction.

## Training persistence

Migration 007 adds append-only `training_settings`, the current revision pointer in `training_state`, and derived `activity_training` rows. Dated HR profiles and method parameters are one revisioned input document. A new library has no personal HR profile. Validation, profile selection, time-in-zone integration, load and daily recurrence are pure functions in `training.py`; job/persistence coordination lives in `training_store.py`.

Imports/rebuilds/sport edits/restore enqueue independent training jobs. Migrated libraries enqueue missing results once at startup, using deduplicated versioned keys. A settings update invalidates training results and queues active activities without recalculating general statistics or routes. Workers calculate outside the write transaction and commit only if stream, metadata revision, settings revision and deletion state still match. Missing/stale result rows are pending, never zero load.

Daily trends are derived on demand from a single read snapshot of settings, active activities and current training results. No mutable fitness cache can survive a deletion or setting change incorrectly. Earlier imported history initializes the requested window. The API and iPhone cache consume the same versioned series; settings/results are included in existing SQLite backups. See [TRAINING.md](TRAINING.md) for input/output contracts and [ALGORITHMS.md](ALGORITHMS.md#training-load-and-fitness-proposed) for formulas.

## Provider checkpoint contract

`Provider.discover(cursor)` returns `Page(activities, next_cursor, has_more)`; each activity has a stable external ID and supported filename. `download` returns original bytes. `sync_page` archives and enqueues every item before saving the page cursor. A failed download leaves the cursor unchanged; replay is safe because import/source identities are unique. A failed decode retains its original and visible job failure, even after the source cursor has advanced.

Only one sync runner per provider/account is supported; concurrent cursor updates are not fenced. Provider scheduling, overlap windows, history reconciliation, conditional downloads, rate limits, and authentication refresh belong in the adapter/coordinator. No live remote provider is enabled in the worker yet. `sync_page` is an exercised library contract, not a claim of complete Garmin automation.

## Backups, exports, and deletion

An online SQLite backup is taken first. The snapshot database determines the immutable originals/streams copied afterward, so concurrent new imports cannot create dangling references. A manifest hashes every included file. Restore verifies hashes, SQLite integrity, and referenced-file completeness, copies into a temporary destination, resets running leases, migrates, and atomically renames into a new library root.

Snapshots include all referenced originals/streams, source mappings, jobs, segment definitions, calculations, and soft-delete/exclusion decisions. They exclude the inbox, unreferenced blobs, and credentials. Treat backups as private location/fitness data. Backup manifests detect accidental corruption; they are not signed against hostile tampering.

Activity deletion uses a database tombstone, with original bytes retained. `POST /api/activities/{id}/restore` restores a deleted activity and queues reanalysis. Re-import never clears a tombstone. Current queries hide tombstoned activities and their records. A trash browser and physical purge policy are not implemented; retain the activity ID to restore through the API.

## UI and deployment boundary

The static UI has no build dependency, no third-party fonts/scripts, and no tile requests. FastAPI serves the package assets. It is intentionally replaceable by a future TypeScript interface without changing processing modules.

The CLI defaults to loopback. Trusted hosts, a custom write header, same-host browser origins and no CORS protect routine cross-origin access. Optional token authentication protects API/documentation; non-loopback binding requires TLS and explicit host configuration. The native iPhone app stores its token in Keychain. The browser inspection UI has no token-login form. This is a single-user credential foundation; no remote deployment or physical-device connection has been configured. See [MOBILE.md](MOBILE.md).

## Performance limits to measure next

Canonical streams are loaded in memory. File/sample limits are 100 MiB and 500,000 samples; the XML/SDK decoder must parse before the sample-count limit can be checked. Single-file CPU/memory work is not yet isolated in a subprocess. API metadata endpoints can read canonical streams to obtain details; add cached summaries and downsampled streams for large histories.

Route matching caps sampled geometry at 400 points; segments at 500. R-tree segment bounds provide a broad shortlist. Matching is currently inside a write transaction to make definition changes and derived updates consistent; large histories/segment catalogs will need snapshot computation and a shorter guarded commit. These are initial personal-scale choices, not proven production capacity.


## Activity statistics and chart presentation

Analysis 1.3.0 shares accepted distance edges with `activity_stats.py`; that module computes moving time, filtered elevation, Minetti GAP and typed km/mile split rows without persistence or network access. `Analysis.splits` has an empty default so older stored analysis JSON still decodes. The existing analysis JSON/provenance transaction stores the new fields; no SQL migration is required. Activity lists remove splits to keep library snapshots small. Original streams, device summary values, record identities and matching methods retain their existing contracts.

`/api/activities/{id}/charts` computes aligned display rows on demand using effective sport metadata and returns stream hash, metadata revision and calculation version. It limits the response to 2–2,000 actual source-sample rows; full-resolution calculations remain independent of thinning. Client line continuity uses block IDs plus nullable values. The raw paginated stream endpoint is unchanged. Chart generation still reads the full canonical recording into memory under the existing archive caps; bounded response size is not a streaming-memory guarantee.


## Activity context and rankings

`activity_context.py` serves a bounded read model over stored derivations. One explicit SQLite read transaction pins the active activity, effort pools, exclusion state and route membership to the same snapshot without taking a write lock or opening canonical streams. Best-effort ranks share the existing records ordering (sport/kind/target, ascending duration or descending power, then start and ID); segment ranks use the current definition and elapsed/start/ID ordering. Deleted activities and excluded/ineligible efforts never enter ranking pools; returned excluded/ineligible rows retain a null rank. A revised segment hides its old effort rows immediately, and metadata invalidation uses the existing derived-row removal.

Each effort collection has an independent 1–200 limit and total count. Route history is limited to 10 recent active summaries with stored analysis version, metrics and warnings. Splits and detailed effort arrays are omitted. This read model introduces no persistent cache, migration or method-version change. Rankings are current-library positions, not a historical achievement timeline. Cross-endpoint detail/chart/context requests are separate snapshots; edits between those requests can require a refresh.


## Activity search and pagination

Designed on 2026-12-09 before implementation (roadmap item 8). `GET /api/activities` keeps its existing plain-list response, `limit`/`offset`/`sport` parameters and `start DESC, id ASC` order for existing clients; its items gain the additive integer `pr_count` (see [ALGORITHMS § Current-library PR count](ALGORITHMS.md#current-library-pr-count-activity-lists)). New clients use `GET /api/activities/search`, advertised by capability `activity_search`:

| Parameter | Meaning |
| --- | --- |
| `q` | Optional keyword text, at most 200 characters. Split on whitespace into at most 8 terms; every term must occur in the visible title (current name override, automatic FIT sport label, or source name). Matching is a substring match that is case-insensitive for ASCII letters only (SQLite `LIKE`, with `%`, `_` and `\` escaped). |
| `sport` | Optional effective sport or supported Garmin subtype, such as `running` or `trail_running`. |
| `start_from`, `start_to` | Optional inclusive calendar dates `YYYY-MM-DD`. Each date is interpreted in `timezone` and converted to a UTC instant range `[start_from 00:00, day after start_to 00:00)`, compared against the stored UTC `start`. Activities with an unknown start are excluded whenever either bound is present. `start_from` later than `start_to` is a 422. |
| `timezone` | IANA zone for the date bounds, default `UTC`. Unknown zones are a 422. |
| `limit` | 1–200, default 50. |
| `cursor` | Opaque `next_cursor` from the previous page. Malformed cursors are a 422. |

Response: `{"items": [...], "total": n, "next_cursor": "…" | null, "limit": n, "order": "start_desc_id_asc", "pr_count_basis": "current_library", "sports": [{"sport": "cycling", "count": 3}, …]}`. Items have the same shape as `GET /api/activities` items (summary, analysis without splits, `pr_count`). `total` counts every activity matching the filters, ignoring the cursor. `sports` counts all non-deleted activities by effective sport and separately by recognized display subtype, independent of the filters. These groups overlap. Selecting a family includes its subtypes.

Pagination is keyset, not offset: rows are ordered newest first by stored UTC `start`, ties broken by ascending activity ID, and activities without a start come last (also ordered by ID). The cursor encodes the last returned `(start, id)`; the next page returns rows strictly after that position. This keeps pages free of duplicates and gaps when newer activities are imported between requests. Each request (page, total, PR counts and sport counts) reads one SQLite snapshot; different pages are different snapshots, so an edit, deletion or reparse between page requests can change `total` or move an activity, and clients still deduplicate by ID. A cursor is only a position and is not bound to the filters; reusing it with other filters returns that filter's rows after the position. Search and counts use stored activity, effort, source, photo and provider summary rows. They never open canonical streams or decompress Garmin details. The existing `activities_start_sport` index serves the order; keyword search scans names, which is acceptable at personal-library scale (measured in VALIDATION when implemented), so no migration is added.

Device names are not part of the summary: the FIT `file_id` manufacturer/product is not stored in the canonical activity, so exposing it would need a parser change and library reparse. Place names (reverse geocoding would send coordinates to a third party; owner decision pending) and tags (no tag model) are also not in the summary. Photo counts and cover IDs are included (see below).

## List geometry and on-demand lap detail

`activity_preview.py` is a pure geometry projection independent of chart/analysis calculation. `/api/activities/{id}/preview?max_points=256` advertises `activity_preview`, accepts 2–512 points, and returns original sample indices, continuity block IDs, preview version 1.0.0 and stream/metadata provenance. Missing GPS, part changes, mixed/non-increasing timestamps and timed gaps over 30 s split blocks; entirely untimed geometry can remain continuous. Point thinning spans the recording with first/last endpoints. When the budget cannot represent all blocks, whole blocks are omitted and IDs stay distinct. `truncated` means valid GPS points were omitted, not that the recording was modified. No archive points are reordered. The endpoint still reads the full immutable canonical stream; response bounds do not bound decode memory.

`lap_stats.py` supplies `/api/activities/{id}/lap-stats` (`activity_lap_stats`) using effective sport metadata. It returns method/source provenance, unchanged source laps and separately labelled derived metrics. The on-demand method avoids reprocessing or mutating historical records for an additional view. Swift DTOs remain optional and capability-gated for older servers.

## Activity photos

Implemented for roadmap item 10; adding and deleting a photo has been confirmed on a physical iPhone. Photos are user content attached to an activity. They never feed calculations, matching or records, so no method version changes.

**Storage.** Migration 010 adds `photo_blobs` (one row per distinct file: SHA-256 hash, relative path, media type, byte count, parsed pixel size) and `activity_photos` (association: stable ID, activity, original hash, optional display and thumbnail hashes, position, optional captured time, created time; unique per activity and original hash). Files live under `photos/<first two hex>/<sha256>.<jpg|heic|png>` in the library data directory, written with the same temporary-file/fsync/atomic-rename helper as originals (directories 0700, files 0600). Identical bytes are stored once, whether they are an original, a derivative, or attached to several activities. A photo ID is the frozen-namespace UUID5 of `photo:<activity id>:<original sha256>`, so retrying an upload after a dropped connection returns the same photo instead of a duplicate.

**Originals.** Uploaded bytes are stored unchanged (byte-for-byte, hash-verified on every read). They may contain EXIF/XMP metadata including camera GPS. The server never parses or extracts metadata from them: it reads only the leading magic bytes (JPEG `FF D8 FF`, PNG signature, or an ISO-BMFF `ftyp` box with a HEIF brand `heic`, `heix`, `heim`, `heis`, `hevc`, `hevx`, `mif1`, `msf1`) and, for JPEG/PNG, the frame/IHDR pixel size. Other content is rejected (422). The cap is 25 MiB per original (413 beyond). Originals are served only by the explicit `…/original` endpoint as an attachment with a generic file name; list responses never contain original metadata.

**Derivatives.** Python has no image codec here (Pillow is deliberately not a dependency), so the client makes them: a display JPEG (long edge at most 2048 px, at most 8 MiB) and a thumbnail JPEG (long edge at most 512 px; the iPhone uses 400; at most 1 MiB). They are uploaded separately to the photo after the original. The server accepts a derivative only if it is a structurally complete JPEG whose segments are limited to APP0 (JFIF), APP2 `ICC_PROFILE`, APP14 (Adobe), the frame/table/scan segments and EOI, with nothing after EOI. APP1 (EXIF and XMP, where GPS lives), APP13 (IPTC/Photoshop), every other APPn, and comments are rejected (422). The validator rejects standard EXIF/XMP/IPTC containers; the trusted iPhone pipeline rebuilds derivatives from pixels. Structural validation does not decode the image or detect arbitrary information embedded in permitted color-profile segments or pixels. Missing derivatives are reported as `null`; clients show a placeholder. Replacing a derivative is allowed (the old blob is removed when unreferenced).

**Captured time.** Optional, supplied by the client as an ISO 8601 date-time with an offset and stored normalized to UTC. The iPhone reads only EXIF `DateTimeOriginal` with `OffsetTimeOriginal` from the original; a missing offset means unknown. Location metadata is never read, used, stored separately or shown.

**Order and cover.** Photos are ordered by `position`; the first photo is the cover (used for list cards). Reordering takes the complete list of the activity's photo IDs; "set cover" moves one photo to the front. New photos are appended.

**Deletion.** Deleting a photo removes its association. Cleanup rechecks references, commits removal of unreferenced blob rows, then unlinks their files. A library-local OS file lock (`.photo-blobs.lock`, retained permanently so processes always lock the same inode) coordinates photo writes/cleanup exclusively with shared photo reads and backups across processes. Uploads cannot reattach a blob between its cleanup commit and unlink. Failed database commits retain files; failed or interrupted unlinks can leave harmless unreferenced files. Activity tombstones hide photos with the activity (photo endpoints return 404) and restore brings them back; activity deletion does not purge photos.

**Backups.** `skrita backup` holds the shared photo lock from before its database snapshot until referenced files have been copied, preventing concurrent deletion or replacement from removing snapshot inputs. It copies every blob referenced by `photo_blobs` and lists it in the manifest; verification requires them (when the table exists) and restore copies them. `doctor` hash-checks photo blobs as well. Photo mutations may wait for an online backup to finish copying files.

**Lists.** Activity list and search items gain `photo_count` and `cover_photo_id` (first photo by position, `null` when none), counted in the same read snapshot.

**API** (capability `activity_photos`; writes need the usual `X-Skrita-Client: local` header; request bodies are raw bytes, no multipart parser is needed):

| Method and path | Purpose |
| --- | --- |
| `GET /api/activities/{id}/photos` | Ordered photos with ID, position, cover flag, captured time, display width/height, and per-variant `{sha256, media_type, byte_count, width, height}` for `original`, `display`, `thumbnail` (`null` when missing), plus upload limits. |
| `POST /api/activities/{id}/photos[?captured_at=…]` | Raw original (≤ 25 MiB). 201 with the photo, or 200 with the existing photo when the same bytes are already attached. |
| `PUT /api/activities/{id}/photos/{photo_id}/display` and `/thumbnail` | Raw metadata-free JPEG derivative, validated as above. |
| `GET /api/activities/{id}/photos/{photo_id}/thumbnail`, `/display` | Derivative bytes (`image/jpeg`, inline). 404 when not uploaded. |
| `GET /api/activities/{id}/photos/{photo_id}/original` | Original bytes as an attachment. The only route that serves them. |
| `PUT /api/activities/{id}/photos/order` | Body `{"photo_ids": [...]}`, a permutation of the current IDs. Returns the list. |
| `POST /api/activities/{id}/photos/{photo_id}/cover` | Move to the front. Returns the list. |
| `DELETE /api/activities/{id}/photos/{photo_id}` | Remove the association; unreferenced blobs are deleted. |

**Clients.** The iPhone makes derivatives with ImageIO (`CGImageSourceCreateThumbnailAtIndex` with the transform applied, so only pixels are carried over), encodes JPEG without properties, then removes every APPn segment other than APP0/APP2-ICC/APP14 and all comments before upload, so the server check passes by construction. The native activity header offers a photo/map carousel and full-screen photo viewer, with cover/reorder/delete actions. List cards retain the requested map and track, with a cover thumbnail/count badge. Photo bytes are held in memory, not the offline snapshot. The web detail makes the same derivatives with a canvas (JPEG/PNG, plus HEIC where the browser decodes it), strips non-essential metadata segments, and supports viewing, ordering, cover and delete; it does not send a captured time.

**Garmin.** The Personal API calls observed in [GARMIN.md](GARMIN.md) (activity list and original file download) expose no photo files, and Garmin's Personal API documentation lists no media endpoint. Garmin photo import is not implemented.

## Training log and annual calendar

Capability `training_log` exposes read-only `GET /api/training/log?year=2026&month=12&tz=America/Denver&sport=running&limit=40` and `GET /api/training/calendar?year=2026&tz=America/Denver&sport=running`. Year is 2–9998, month 1–12, and the log limit is 1–100 activities per day. Invalid timezones return 422. Timezone and sport are optional. `TrainingLogService` owns grouping and totals separately from HTTP and native presentation.

The log returns month totals and full overlapping weeks/days with bounded activity rows. The calendar returns year totals and 12 month tiles with daily totals. Both carry method version, timezone, sport counts, undated/pending counts, explicit missing metric counts and `tag_filter_available: false`. See ALGORITHMS for date, duration and PR semantics. The iPhone loads these views in the foreground; no calendar offline cache or tag model is implied.

## Garmin physiology and data archive

Migration 012 adds `device_thresholds` (FTP and heart-rate settings read from each FIT original by a `thresholds` job), `daily_resting_hr` and `physiology_state`. Migration 013 adds `garmin_data`, the unmodified archive of every other Garmin response. Contracts: [GARMIN.md § Data archive](GARMIN.md#data-archive); profile rules: [ALGORITHMS § Profiles from Garmin](ALGORITHMS.md#profiles-from-garmin). Both hold private health data and stay inside the library and its backups. A failure in either never fails the activity sync. Migration 014 adds `provider_changes` (differences between Garmin and the library, reported for the owner to accept or ignore) and `sync_state.last_change_listing`; see [GARMIN.md § Edits and deletions](GARMIN.md#edits-and-deletions-in-garmin).

## Power analysis

Capability `power_analysis`; methods in [ALGORITHMS.md](ALGORITHMS.md#power-analysis-power-method-100). Migration 011 adds append-only `power_settings` with a `power_state` pointer, and `activity_power` (one FTP-independent measurement per activity, keyed by stream hash and method version). A `power` job is queued with each analysis only when no current measurement exists; `rebuild` forces one. Existing libraries queue one job per activity at the first start after upgrading.

| Request | Result |
| --- | --- |
| `GET`/`PUT /api/power/settings`, `GET /api/power/settings/history` | Revisioned plan: dated FTP per group, zone bounds, minimum coverage. A stale `expected_revision` returns 409. |
| `GET /api/activities/{id}/power` | `ready`, `pending` or `failed`, with curve, weighted power, intensity, load, zones and warnings. |
| `GET /api/power/curve?sport=&start=&end=&tz=` | Library curve for one sport, with the source activity per duration. Without `sport`, the one with most power recordings. |
| `GET /api/power/ftp?sport=&tz=` | Configured FTP for the sport's group, and monthly estimates. |
