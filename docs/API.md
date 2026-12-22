# HTTP API

The server's contract with the iPhone app, the web interface and scripts. Design background is in [ARCHITECTURE.md](ARCHITECTURE.md).

Open `/docs` for generated OpenAPI documentation. API requests never need a third-party map service. The minimal UI uses a local SVG track outline.

All writes require `X-Skrita-Client: local`, and browser writes must originate from the same host/port. The default server binds to loopback. Optional private token-file authentication protects API reads/writes/downloads and documentation; non-loopback CLI binding additionally requires TLS and an explicit allowed hostname. Both the iPhone app and the web interface support the token. See [docs/MOBILE.md](MOBILE.md) before configuring phone access.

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

Activity search: `GET /api/activities/search?q=trail&sport=running&start_from=2026-01-01&start_to=2026-03-31&timezone=America/Denver&limit=50` (capability `activity_search`) returns `{items, total, next_cursor, limit, order, pr_count_basis, sports}`. Pass `next_cursor` back as `cursor` for the next page; order is newest stored start first, ties by ID, unknown starts last. Keyword terms must all occur in the displayed title (ASCII case-insensitive). Date bounds are inclusive calendar days in `timezone`. `GET /api/activities` keeps its plain-list, offset-paged contract. Items from both carry `pr_count`: the activity's best efforts that are records in the **current** library (the `/api/records` ranking), not achievements as of the activity date. See [ARCHITECTURE § Activity search](ARCHITECTURE.md#activity-search-and-pagination) and [ALGORITHMS § Current-library PR count](ALGORITHMS.md#current-library-pr-count-activity-lists).

Activity-card map previews: `GET /api/activities/{id}/preview?max_points=256` (2–512 points; `activity_preview`). Original sample indices and block IDs preserve continuity; clients must never join different blocks. Derived device-lap statistics: `GET /api/activities/{id}/lap-stats` (`activity_lap_stats`), with unchanged source totals, independently versioned calculations, coverage, warnings and stream/metadata provenance.

Home cards: `GET /api/home?tz=America/Denver&sport=running&as_of=2026-12-09` (capability `home_cards`; `tz` defaults to the training reporting timezone, `as_of` to today there, `sport` is optional) returns this week's totals with a 12-week series, streak in weeks, two-week training log, fitness trend, weekly Skrita HRR zone load with usual range, 30-day zone time, five most recent current-library best efforts and this-month vs last-month cumulative series. `GET /api/progress?range=7D|28D|1M|3M|6M|YTD|1Y|3Y|ALL&tz=…&sport=…&as_of=…` returns distance, elevation gain, moving time and count totals, buckets and % change against the prior equal range. Both read stored analysis/training/effort results in one SQLite snapshot and never read recordings; weeks start Monday in `tz`. Methods: [ALGORITHMS § Home cards](ALGORITHMS.md#home-cards-and-progress-home-method-100).

Garmin changes: capability `garmin_changes`. `GET /api/garmin/changes` lists open differences (kind `deleted`, `sport` or `edited`, with the activity and a detail object). `POST /api/garmin/changes/{garmin_activity_id}/{kind}` with `{"action":"accept"|"ignore"}` decides one: 404 if none is open, 409 if already settled or the activity changed, 422 if it cannot be applied (for example no matching sport). The Garmin status in `/api/status` has an `open_changes` count. See [GARMIN.md](GARMIN.md#edits-and-deletions-in-garmin).

Activity photos: capability `activity_photos` supports private originals, metadata-free display/thumbnail JPEGs, ordering and cover selection via `/api/activities/{id}/photos`. The iPhone supplies derivatives and preserves the map/track on list cards. Photos are included in backups; see [storage and privacy contract](ARCHITECTURE.md#activity-photos). The web activity page can view, add, order, set the cover and delete. Garmin offers no photo files to import.

Client capabilities and library identity: `/api/capabilities`. Metadata: `GET/PATCH /api/activities/{id}/metadata` (PATCH requires `expected_revision`; absent fields stay unchanged, null clears). History: `/api/activities/{id}/history`. Reparse one original: `POST /api/imports/{hash}/reparse`. Available override categories: `/api/sports`.

List, search and detail preserve `name` and include `automatic_title` and `name_overridden`. On FIT imports, use the automatic title when there is no explicit name override. Other formats have a null automatic title. Older snapshots can lack these fields.

The `display_names` capability indicates that name-only edits preserve existing calculated results and do not queue analysis. Metadata `revision` and activity detail `metadata_revision` are edit revisions. Calculation provenance such as `analysis_input.metadata_revision` retains the calculation revision. Existing revisions remain valid, and only sport edits advance it going forward. Preview, lap and chart provenance likewise uses the calculation revision. Clearing a name restores the source name. All six track downloads keep source names in their bodies and filenames. The library interchange export still carries override metadata separately.

Training calendar: `GET /api/training/log?year=2026&month=12` and `GET /api/training/calendar?year=2026` (capability `training_log`) return stored-result weekly/day and annual/month totals with optional `tz` and `sport` filters. The iPhone Training tab opens the weekly log and year view. Missing-value counts and current-library PR semantics remain explicit.

Power analysis: capability `power_analysis`; settings `GET/PUT /api/power/settings`, per activity `/api/activities/{id}/power`, library curve `/api/power/curve`, FTP history `/api/power/ftp`. Enter FTP in the web Power tab or with `skrita power-settings`; see [docs/TRAINING.md](TRAINING.md#functional-threshold-power-ftp).

Pace analysis: capability `pace_analysis`; settings `GET/PUT /api/pace/settings`, per run `/api/activities/{id}/pace`, race predictions and current zones `/api/pace/predictions?as_of=2026-12-16&days=90&tz=America/Denver`. Paces are seconds per kilometre. Enter a threshold in the web Pace tab or with `skrita pace-settings`; see [docs/TRAINING.md](TRAINING.md#threshold-pace).

Training settings: `GET/PUT /api/training/settings`; revision history: `/api/training/settings/history`; individual load/coverage/zones: `/api/activities/{id}/training`; daily trends: `/api/training/series?start=2026-01-01&end=2026-02-01`. See [training configuration](TRAINING.md) for the JSON input and missing-data rules. No personal heart-rate values are configured by default.

Creating a segment uses a name, activity ID, and zero-based inclusive start/end sample indices. The optional `expected_stream_hash` and `expected_sport` fields reject creation if the recording or effective sport changed while selecting. `GET /api/activities/{id}/segment-geometry` returns bounded chart-compatible GPS points with original indices, `stream_hash` and effective `sport`. Optional `start_index` and `end_index` request exact endpoints in the returned points. Distances accumulate GPS geometry only within uninterrupted blocks and exclude gaps. Stream pagination returns the offset and total count. The browser displays at most the first 10,000 samples; API pagination exposes the rest.

## Discovery

`GET /api/discovery` returns the latest scan, usable and scanned counts, stale/running/failure indicators, up to 100 repeated whole routes, and reviewable segment suggestions. Each item includes dated activity references in `activity_dates`, bounded preview points, reference activity and stream hash, distinct activity IDs, years and 12 UTC month counts. Suggestions include inclusive source indices and optional net elevation change. Removed, reclassified or reparsed contributors invalidate their suggestions. The feature flags are `route_discovery` and `segment_editor`.

`POST /api/discovery/scan` starts one scan per server and returns 202. Refresh discovery for status. No segment is saved by this endpoint. Only an explicit `POST /api/segments` creates a segment and starts backfill.

## Personal segment results

The capability is `segment_results`. Activity context includes independent `suggested_segments`, `suggested_segment_total` and `suggestions_stale` fields alongside the saved effort list. Each group uses the context limit. Activity list and search can include a presentation-only `display_sport` from the stored Garmin summary.

* `GET /api/segment-results/{id}` returns current geometry and personal history, ordered by elapsed time. Add `?suggested=true` for a scan suggestion. Ranks are null for excluded or ineligible attempts.
* `GET /api/segment-results/{id}/efforts/{effort_id}` accepts the same query flag. It reads the selected recording for a bounded distance-linked profile and observed sensor means. Unknown, mismatched, deleted or superseded attempts return 404. A recording gap across the requested interval returns 422.

## Garmin insights

These read-only views use the same library authentication as other activities. They never contact Garmin on demand.

* `garmin_context` adds nullable `display_sport`, `garmin` and `terrain` on `GET /api/activities/{id}`. Date-stamped terrain legs carry signed metres, elapsed seconds and signed metres per hour. Garmin values are selected numeric fields, optional focus and split summaries. Unknowns are omitted. Raw archive payloads stay on the server.
* Activity list and search accept either a sport family or an exact supported display subtype. Counts in `sports` can overlap. Matching, record ranks, Home and training still use the effective sport.
* `GET /api/garmin/coverage` reports counts of active Garmin imports and available detail responses, datasets attempted, request keys in error and open review items, with `last_attempt`. It counts source files once even when a file holds multiple sessions.
* `insights` enables `GET /api/insights`, with optional `tz` and `as_of=YYYY-MM-DD`. It returns today's state and reasons, up to three focus items, a load range for the week, four-week comparisons, intensity shares, personal recovery patterns and sources. Unknown values are null. Method: [ALGORITHMS § Insights](ALGORITHMS.md#insights-110).
* `session_log` enables `GET /api/log?today=YYYY-MM-DD` (background text `about` and `entries` from the last 28 days and later, newest first), `POST /api/log` with `day`, `text` and optional `strength`, `minutes` and `pain` (201 with the new `id`), `DELETE /api/log/{id}` and `PUT /api/log/about` with `text`. Entries never become activities. Method: [ALGORITHMS § Session log](ALGORITHMS.md#session-log).
* `coach` is present only when the server runs with `--coach`. `GET /api/coach` returns `running`, the last `error`, the newest `note` and the `providers` in order. `POST /api/coach`, with optional `tz`, `as_of` and `units=metric|imperial`, sends the health summary to a model, answers 202 and writes the note in the background. While one is being written, another request changes nothing. A note has `headline`, `summary`, three `days`, `watch`, `as_of`, `created_at`, `model` and `skipped` (models that failed, with reasons). Method: [ALGORITHMS § Coach](ALGORITHMS.md#coach-110).
* `garmin_trends` enables `GET /api/garmin/trends?end=YYYY-MM-DD`. Optional `span` accepts `28d` (default), `1mo`, `3mo`, `1yr`, `3yr` and `all`. The response reports inclusive bucket starts and ends, granularity and total calendar days. Each metric includes chronological nullable values, counts by bucket, recorded-day counts and daily means for this and the preceding equal window. All history has no prior comparison. The response includes a method version and the latest successful fetch timestamp by contributing dataset. A missing mean is null.
