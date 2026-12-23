# iPhone architecture and connection plan

The user selected iPhone first on December 6, 2026. `mobile/ios/` contains a native SwiftUI app and a separately testable Foundation package. Its screens are a replaceable inspection interface; the current priority is the data and connection foundation.

```mermaid
flowchart LR
  Garmin[Future official Garmin adapter] --> Ingest[Original archive and jobs]
  Files[FIT / GPX / TCX files] --> Ingest
  Ingest --> Core[Python parsing and analysis]
  Core --> DB[SQLite and immutable streams]
  DB --> API[Versioned API]
  API -->|HTTPS and bearer token| Native[Swift repository]
  Native --> Cache[Private offline snapshot]
  Native --> UI[SwiftUI iPhone app]
  Keys[iOS Keychain] --> Native
```

The backend owns original recordings, calculations, route/segment definitions, records, and provider ingestion. The phone displays those results. It does not duplicate algorithms or pretend its cache is the canonical library. Running the server remains necessary for new processing. Garmin sync runs on the server ([GARMIN.md](GARMIN.md)); the phone has no Garmin connection of its own.

## Contracts and lifecycle

`GET /api/capabilities` returns API version 1, stable library identity, available capabilities, authentication mode, supported file formats, and the truthful Garmin sync flag. Library identity persists in SQLite and backups. Incompatible API versions fail before the client accepts a snapshot.

The client fetches paged activities (up to 5,000), records, segment definitions, and processing status. A refresh updates the snapshot only after every requested resource succeeds. Pagination is bounded and deduplicates IDs, but does not freeze the whole server database across HTTP requests; concurrent library edits can require another refresh for a fully current view. A truncated history is labeled. Servers advertising `activity_search` fill the snapshot with keyset pages (no skips or repeats when activities arrive mid-refresh), and the connected Activities list browses the whole history beyond the snapshot with server pages; see the search section below. Delta synchronization of the offline snapshot is future work.

The snapshot includes activity summaries/metrics, records, segments, versioned daily training trends (when advertised by the server), and last observed server status. It does not cache original recordings, GPS streams, or segment effort histories. A failed refresh preserves the last complete snapshot with its saved timestamp and an error state. Corrupt/unsupported caches can be discarded and refetched. Cache generation tickets and UI connection generations prevent old in-flight requests from repopulating a cleared connection or replacing a newer view.

Connection settings persist the server URL in app preferences and the access token in Keychain using `WhenUnlockedThisDeviceOnly`. The token is not included in cache, URLs, source code, exports, or error messages. Cache files use iOS file protection, atomic writes, and exclusion from device backups. Disconnect removes credentials and the cached snapshot without deleting backend originals.

Refresh, segment history, and Files uploads are foreground operations. No background task entitlement or always-running phone sync is claimed. Foreground upload feeds the existing content-deduplicated backend import queue; a successful HTTP 202 means archived/queued, not analyzed. Upload retries can safely repeat identical content, but the current app has no durable pending-upload queue.

## Network access

Default backend behavior remains loopback-only, with no token needed for the local inspection UI. Simulator builds may use `http://127.0.0.1:8765`; physical-phone builds reject HTTP. Physical phones require HTTPS, a library token, and the server advertising authentication. URL credentials, query strings, non-root paths, and redirects are rejected. TLS verification uses the system trust store with no certificate bypass.

The server's optional token is separate from any future Garmin credential. Generate it in a private location after creating the library:

```sh
.venv/bin/skrita --data-dir data/personal init
.venv/bin/skrita create-access-token data/personal/server-access.token

# Authenticated loopback service, suitable behind a separately configured HTTPS proxy.
.venv/bin/skrita --data-dir data/personal serve \
  --access-token-file data/personal/server-access.token \
  --allow-host library.example
```

The generator uses a cryptographically random token, creates a new file with mode 0600, and never prints its contents. Existing files are not overwritten. The server refuses permissive token-file permissions. Enter the token locally into the phone's secure connection field; do not put it in chat or a URL. Token files are ignored by the project and excluded from library snapshots.

Direct network binding requires all of: a token file, TLS certificate/key, and an exact allowed HTTP hostname:

```sh
.venv/bin/skrita --data-dir data/personal serve \
  --host 0.0.0.0 --allow-host library.example \
  --access-token-file data/personal/server-access.token \
  --tls-cert /path/to/trusted-certificate.pem --tls-key /path/to/private-key.pem
```

### Private remote access

The owner's deployment uses Tailscale, which supplies a trusted HTTPS certificate and limits access to the owner's devices. The server stays on loopback; Tailscale proxies to it:

```sh
.venv/bin/skrita --data-dir data/personal service install \
  --access-token-file data/personal/server-access.token --allow-host <mac>.<tailnet>.ts.net
tailscale serve --bg --https=8766 http://127.0.0.1:8766    # tailnet only; never Funnel
```

The app and browser then use `https://<mac>.<tailnet>.ts.net:8766` with the token. Pick a port no other app on the Mac publishes through Tailscale.

When token mode is enabled, API reads/writes/downloads and API documentation require `Authorization: Bearer …`. Write requests also retain the existing local-client header and same-origin browser checks. Token comparison is constant-time. The native client sends the required headers. The browser interface prompts once for the token and keeps it in that browser's local storage. Activity exports use authenticated downloads.

This is a personal, single-credential deployment model. It is not multi-user authorization, device-specific revocation, or a public hosting service. Rotate the file and restart the service to revoke the old token; reconnect clients afterward. Authentication tests are local/mocked; the owner's iPhone uses this setup over private HTTPS.

## Native boundaries and validation

The Foundation package owns DTO decoding, transport, endpoint validation, capability checks, snapshot persistence, and repository operations. SwiftUI owns presentation and foreground lifecycle; Keychain access stays in the application layer. The synthetic fixture is generated through FastAPI by `scripts/export_mobile_fixture.py`, and native tests decode it to catch backend/client drift.

The transport currently checks a 20 MiB response limit after buffering the response. Foreground uploads cap selected files at 100 MiB and use mapped file reads. Streaming response limits, background file uploads, task cancellation UX, large-library performance, localization, and accessibility audits remain follow-up work. No medical, location-recording, or HealthKit permission is requested.

Reference APIs used: [Apple's SwiftUI model-data guidance](https://developer.apple.com/documentation/swiftui/managing-model-data-in-your-app), [Keychain services](https://developer.apple.com/documentation/security/keychain-services), and [App Transport Security configuration](https://developer.apple.com/documentation/bundleresources/information-property-list/nsapptransportsecurity). These inform implementation boundaries; observed project test results are in [VALIDATION.md](VALIDATION.md).

Simulator runtime validation uses local ad-hoc signing rather than `CODE_SIGNING_ALLOWED=NO`, because unsigned apps cannot exercise Keychain correctly. The hosted Keychain round-trip and two UI tests passed; details are recorded in [VALIDATION.md](VALIDATION.md). The native Training tab uses the server method and keeps missing-data/warm-up indicators; no independent phone calculation is performed.


## Activity statistics and charts — December 8, 2026

The activity screen fetches detail, optional `activity_charts`, optional `hr_zone_load`, and optional `activity_context` after the capability handshake. Summary snapshots remain compact because list responses exclude splits. Full activity details/charts are foreground reads, not yet persisted for offline use; an unavailable server leaves the cached summary visible with a retry action. Generation checks prevent results from a previous connection being displayed.

The body presents moving-time/pace (or speed), filtered elevation, separate device elevation, source calories when available, km/mile splits, linked distance charts with a selected map position, original device laps and HRR zone exposure/load. Missing values stay labelled unknown (pace uses a dash). Zones without usable HR/profile data remain unavailable, rather than five zero-duration zones. Charts share server block IDs and break at missing data; no native calculations duplicate the backend's algorithms. Minetti GAP is labelled as an independent estimate. Chart rows are display-thinned to at most 2,000 points.

The activity context adds matched-route history (up to 10 recent activities), ranked best efforts, current-definition segment efforts and top-three results from the returned effort rows. Rankings describe the current eligible library, not historical achievements at activity time. Effort collections default to 50 rows each and show truncation counts. Route/segment matching remains provisional. A full-screen MapKit view preserves chart block/null-coordinate breaks and selection. Older servers without chart capability show start/finish markers only; their thinned legacy track lacks continuity metadata.

Detail caching, weather/device/place extraction and sport editing are still outstanding. Photo support is described below. The main navigation redesign remains in ROADMAP. The synthetic `demo-*.json` files are generated only by `scripts/export_mobile_fixture.py`, never from a personal server.


## Activity cards and lap detail — December 9, 2026

The Activities list now renders cards with date/sport, distance, moving time, elevation and pace/speed, plus a non-interactive MapKit track preview. The map is part of the card's navigation target. Track lines follow preview block boundaries; sparse coordinates show markers and missing GPS has an explicit empty state. Search, filters and progressive pages are described below.

Visible cards request `activity_preview` only when advertised. The MainActor preview coordinator limits active requests to three, queued shared tasks to 30, and cached previews to 80. Disappearing cards release waiter references; the last waiter cancels its task. Queue capacity waits are cancellation-aware. Request IDs and connection/preview epochs guard cache insertion and cleanup; successful refresh and connection/demo changes invalidate previews. Preview data is memory-only: an offline cached summary does not guarantee a map. The fictional demo derives previews from bundled chart geometry.

`activity_lap_stats` adds optional versioned lap detail. Expanding a device-lap row shows preserved source totals separately from derived moving time, distance, pace/GAP and sensor means, with coverage and warnings. The backend owns all calculations; missing values stay unknown. Synthetic FIT fixture tests exercise non-empty lap JSON, including measured zero power and shared lap boundaries.

The app now has an opaque 1024-square icon asset in `App/Assets.xcassets`, generated from the provisional dark/green switchback concept described in [icon notes](design/ICON.md). The generated Xcode project names AppIcon explicitly; no signing team is stored in it.

## Activities search, filters and progressive pages — December 9, 2026

The Activities tab has a keyword search field (`.searchable`), a sport picker and an optional date range. When the server advertises `activity_search`, every change requests the first keyset page (50 rows) of `GET /api/activities/search`; the list then loads the next page when a row within ten of the end appears (infinite scroll), deduplicating by ID. History beyond the 5,000-summary offline snapshot is therefore browsable while connected. Date ranges are inclusive calendar days in the phone's current time zone, sent with that zone's identifier. The header shows the server's matching total; the sport picker uses the server's library-wide sport counts. Typing is debounced 300 ms and superseded searches are discarded by a request token and the connection generation.

Offline, demo and older-server behaviour is unchanged in what is stored: the snapshot still holds up to 5,000 summaries (filled with keyset pages when the server supports them) and is the offline cache. Without `activity_search`, in the fictional demo, while starting before the first refresh, or when the first search page fails, the same filters select and page the saved summaries locally (`LocalActivitySearch`) with the same order, and the list says it is searching the summaries saved on this phone. This only selects rows; nothing is calculated on the phone. Local keyword matching folds case for all scripts while the server folds ASCII only. A failed later page keeps the shown rows and offers a retry.

Cards show a trophy with `pr_count` when it is above zero and analysis exists: the activity's best efforts that are records in the **current** library, labelled as such in the list footer and the accessibility label, not achievements at recording time. Older servers and caches omit the field and show no trophy. Device names, place names and tags are not shown: the device is not stored in the canonical activity, reverse geocoding awaits an owner decision, no tag model exists. Photo count/cover badges preserve the map and track on cards.

Debug-only UI-test hooks: `--uitest-page-size N` shrinks pages to exercise infinite scroll; the UI tests read `SKRITA_UITEST_URL` (pass `TEST_RUNNER_SKRITA_UITEST_URL=…` to xcodebuild) to target a synthetic server other than port 8765. `search-contract.json` is a synthetic keyset page generated by `scripts/export_mobile_fixture.py`.

## Home cards — December 9, 2026

Navigation now follows UI_SPEC: **Home · Activities · Training · Settings**. Records and Segments open from links at the bottom of Home. Home shows, when the server advertises `home_cards`: this week (distance, filtered elevation gain, moving time, count) with a 12-week chart of the chosen metric and a Progress drill-down (metric chips, 7D/1M/3M/6M/YTD/1Y, total and % change vs the prior equal range); streak in weeks (current, longest, recent runs); a two-week training log with dots coloured by sport and sized by duration; fitness with 30-day change and trend (drill-down: fitness, fatigue, form); weekly Skrita HRR zone load against the usual range with day-by-day cumulative lines (drill-down: 12-week bars with the band and this week's activities); 30-day HRR zone time vs the prior 30 days; the five most recent current-library best efforts; and this month vs last month cumulative lines. A sport filter (All or one sport) re-requests every card. Compare-date-range overlay is not implemented yet.

The phone sends its current IANA timezone; the server owns every calculation ([methods](ALGORITHMS.md#home-cards-and-progress-home-method-100)). Home and Progress are foreground reads kept in memory only, like activity detail: they are not part of the offline snapshot, a failed reload keeps the last values on screen with an error, and generation checks discard responses from an earlier connection. Activities named by cards open their detail only when they are in the loaded snapshot. Older servers without `home_cards` show an explanatory empty state; Records, Segments, Activities and Training keep working.

Demo mode shows one fictional library: 49 outings in five sports from April 2025 to its fixed last day, 2026-04-15 (America/Denver), with four years of invented Garmin readings. `scripts/demo_library.py` computes the routes, recordings and readings, and `scripts/export_mobile_fixture.py` stores the server's answers in four bundled files. `demo-library.json`, `demo-details.json` and `demo-home.json` hold the snapshot, activity details and Home values. `demo-responses.json` answers the read-only screens (Garmin trends, training ranges, calendar, power, pace, routes and segment results) through `DemoTransport`, which never opens a connection. Ranges therefore end on the last demo day, without arrows or an end date. Sport filters are left out of the demo calendar to keep the bundle small. Editing, importing, exporting and segment creation need a connected library. The UI test for a live server reads `TEST_RUNNER_SKRITA_UITEST_URL` (default `http://127.0.0.1:8765`).


## Activity photos

Capability `activity_photos` enables foreground photo picking and uploads to the private server. JPEG, PNG and HEIC originals are preserved; ImageIO creates oriented display/thumbnail JPEGs with metadata removed. Upload retries use the original content hash to avoid duplicate associations. Missing derivatives remain placeholders and can be repaired by adding the same photo again.

Photos sit in a strip below the detail map (until December 15 they shared a paging carousel, which disabled map dragging and reset its zoom). The map keeps panning and zooming, and opens on the whole track. The full-screen viewer supports cover selection, ordering and confirmed deletion. Cards keep their map/track and show a cover thumbnail/count badge. Originals can contain EXIF location, but the app never displays or extracts that location; image previews use metadata-free derivatives. Photos are not persisted in the offline snapshot. Garmin photo import and web photo UI remain unimplemented. Real-device photo picker, memory behavior with large camera images, and authenticated uploads still require phone review.


## Training calendar

Training → Training log and calendar opens the foreground calendar (`training_log` capability). Weekly views show Monday–Sunday activity bubbles sized by distance or time, sport colors, names and month/week totals. Year view shows month tiles, daily time bars and year totals; selecting a tile opens that month's log. Tapping a bubble opens that activity; activities missing from the loaded snapshot cannot be opened until a refresh. Month/year selection and sport filters use server-local date buckets rather than rebucketing on the phone. Missing values and elapsed-time fallbacks are labelled. Older servers show an explicit unavailable message. The demo covers 2025 and 2026. Calendar data is not stored in the offline cache; tag filters remain a refinement. Connection-generation and request checks discard stale responses.

## Power

Capability `power_analysis` adds a Power analysis section to activity detail, and Training → Power curve and FTP with sport and range choices, configured FTP and monthly estimates. All values come from the server. FTP is entered in the web app or CLI, not on the phone.

## Units

Imperial (mi, ft, mph, /mi) is the default; **Settings → Units** switches to metric. The choice is stored on the phone and only changes display: the server, stored values and exports stay metric. Formatting lives in `SkritaCore/Units.swift`; add new distance, elevation, speed or pace text there. Best-effort targets keep their names (400 m, 1 mi, 5 km, marathon) in both systems. The web app has its own **Units** menu, stored per browser.

## Track line breaks

The detail map draws one line unless positions are missing or there is a recording gap (more than 30 seconds, or four times the usual spacing in thinned recordings, and over 50 m). Chart `block` values are not GPS breaks: they also change when any sensor value appears or disappears. Rule: `SkritaCore/TrackSections.swift`; the web map uses the same one.

## Training trend chart

`TrainingTrendChart` (Training tab and Home → Fitness) has a date axis. Touch and hold, then slide, to read a day: a vertical line follows the finger and a tip shows the date, fitness, fatigue, form and load. Use solid colors in chart annotations; SwiftUI materials draw black there.

## Activity names, memories and maps

With a connected server advertising `display_names`, open an activity → **••• → Rename activity**. Clear the field to type a new label or use **Restore automatic title** for FIT or **Restore original name** for GPX and TCX after saving an override. Concurrent edits require a reload. The app updates labels in the feed, cached summaries and records without advancing the snapshot's refresh date. An offline connection cannot save an edit. Track downloads retain the source name.

**On this day** appears below the newest card in the unfiltered Activities feed. It selects one exact month/day anniversary in the phone's timezone from the saved summaries (up to 5,000), favoring photos, then the most recent eligible year. February 29 matches only February 29. It remembers the display and dismissal dates per library on the phone, skips the next six calendar days and sends no notification. The demo always uses its fixed last day and does not store the dismissal.

The feed map remains passive. On detail, toggle standard/satellite imagery and fit the full route after panning. The map uses an outlined line with start/finish symbols and a combined flag within 25 m. A separate photo strip keeps the map draggable.

## Sport display and chart scales

Foot activities show moving pace, with grade adjustment where present. Cycling, skiing and other non-foot activities show speed in the selected display units, including split and device lap moving speed converted from the calculated moving pace. Downhill skiing and snowboarding emphasize descent. Lift and traverse time can be present. Cycling defaults to power when present and cross-country skiing to cadence when present, alongside elevation, speed and heart rate. **Visible charts** lists available distance-based series. A summary value alone is insufficient to plot a series. There is no lift detector or new performance calculation. Elevation spans the displayed samples with an 8% margin on each side, at least one metre before conversion.

## Finding and creating segments

From **Home → Explore routes and segments**, filter by sport, open a suggested stretch or a repeated route, and inspect the map, monthly distribution and matching outings. The local scan includes all active recordings. Individual activities outside the phone's saved summaries cannot open from this list. **Update suggestions** appears when the library has changed. A previous successful report remains available during a scan.

Choose **Review and create segment** on a suggestion, or **••• → Create segment** on an activity. The highlighted line, sliders and step buttons select original sample indices from up to 2,000 displayed points. A suggestion pins both exact endpoints. Save requires a name and at least 50 continuous GPS metres. Creation rechecks the source stream and sport, then queues the usual background comparison. Matching remains provisional pending independently labelled validation.

## Your results

An activity lists its matched segments above the charts. Tap one to open the matched effort, course, elapsed time, grade, personal history and fastest time. Suggested matches are marked separately. The same view opens from a saved segment or from **Your results** on a suggestion. Pick another attempt in the history list or on its timeline. **Analyze effort** opens linked charts. Choose a top-three effort to compare with dashed lines at the same relative distance. Recorded data and permissions stay in the private library. The app does not use public rankings. The interaction design follows the personal parts of [Strava's results guide](https://support.strava.com/en-us/articles/15401900-how-do-i-view-my-segment-results-on-strava).

For an unnamed FIT recording, the main title uses the display sport. The feed and detail show **Backcountry Skiing** when Garmin identifies a backcountry ski within the alpine family. The feed shows **Climbed**. A custom name takes priority, with the sport on the subtitle line. Source names, speed charts, underlying classifications, route groups and records are unchanged. Settings shows the installed version and build. Returning to the foreground with a snapshot over five minutes old requests a refresh. A direct file import without a Garmin summary can lack that display label.

## Insights

**Home → Insights** opens the daily summary: how hard to train today and why, up to three things to focus on, a load range for the week, the last four weeks against your usual and last year, intensity, and what affects your recovery. The server calculates all of it ([method](ALGORITHMS.md#insights-110)); the phone only presents it. It needs a server with the `insights` capability. The demo shows a bundled example.

**Your log**, further down on Insights, records sessions the watch missed, such as strength work, with optional duration and pain. Pick a later day to log a plan. **About you** holds goals, injuries and your usual week. Swipe an entry to delete it. The coach reads both.

With a server started with `--coach`, Insights also shows a written note with a plan for three days, and a button to write a new one. The server writes one by itself each morning. The phone only talks to your server; [what is sent on to an AI service](ALGORITHMS.md#coach-110) is decided there. The demo's note is an example, and the demo never contacts a model.

## Garmin insights

**Activities → Feed layout** switches between Full and Compact. Compact keeps the summary, record and photo counts and skips preview requests. The choice persists on the phone. Search accepts broad sport families and their supported Garmin subtypes. A trail run appears in both Running and Trail Running. A direct FIT file can also supply a subtype on detail, even when its feed row lacks a provider summary.

**Activity → Terrain** estimates climbs and descents using the smoothed elevation profile. Tap or slide across multiple legs, or expand the list to select one by time. The single-leg view shows the numbers directly. **From Garmin** shows available device totals and activity-specific stats. Expand **More from the device** for sensor measurements. Device training load remains separate from Skrita load. The Training log switches to day rows and a single-column year at accessibility text sizes.

**Home → Garmin trends** and **Settings → Garmin archive** show all seven measurements on a single scrolling page. The date arrows move all charts together. Tap a bar or point to highlight one interval across charts, or touch and hold, then slide, to move through them. The last one stays highlighted; tap it to clear. Each card includes recorded-day counts and a comparison to the previous 28 days when available. Missing readings remain blank. The archive section also shows file coverage, retries and pending Garmin differences. Use web Settings to review differences. These screens require a connected server. The phone does not download the underlying health archive.

## Chart ranges

Use **28D, 1M, 3M, 1Y, 3Y, All** on Garmin trends, Training, Fitness, load, Power, Progress, segment history and route seasonality. Tap the dates to pick an end date or return to today. The arrows move by one window. Garmin and Training start at 28 days. All shows the available history through the end date. Garmin sensor history can start later than recorded training history.

Home summaries keep their calendar context. Open a card for the controls. Monthly has **Explore other date ranges** for cumulative totals. Progress also offers 7 days, 6 months and year to date in the calendar sheet. Segment ranks remain across the library. The Training chart samples long histories and labels the spacing. Load bars show recorded totals and mark incomplete periods. Changing the range does not change calculations or source data.

Activity and segment analysis use whole, half or quarter distance with a position slider. Power curves can focus on shorter or longer efforts. Terrain profiles over eight legs can focus on eight near the selection. A connected server is required for history beyond the phone snapshot.
