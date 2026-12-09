# Roadmap

The single ordered list of what to build next. README.md and PROGRESS.md link here instead of keeping their own lists. Update the status column when work starts or finishes; record the detail of finished work in PROGRESS.md.

Status values: **next**, **in progress**, **blocked** (with the blocker), **done**.

| # | Item | Status | Detail |
| --- | --- | --- | --- |
| 1 | Rename to Skrita | done | Package, CLI, API header, environment variables and iOS project renamed. Stable-ID namespace intentionally unchanged. The local checkout folder may still be `not-strava`. |
| 2 | Automatic Garmin sync and history backfill | done | Personal API key in Keychain, `skrita garmin connect`, 15-minute polling plus **Sync now** (web button, iPhone button, `POST /api/garmin/sync`), full-history backfill (FIT, plus TCX/GPX for old uploads). Runs at login (`skrita service install`), warns 14 days before the recorded key expiry (`garmin key-expiry`). See [GARMIN.md](GARMIN.md). Remaining: Gate 1 latency — `garmin status` reports `newest_activity_end_to_stored_minutes` after the next routinely synced activity; record it in VALIDATION.md. |
| 3 | Compare imported values with Garmin's own summaries | in progress | `skrita garmin compare` exists; Garmin summaries are stored per activity. Parser 1.1.0 / analysis 1.2.0 fixed elapsed (0.5% → 96% within 2 s) and gap distance; results in [VALIDATION.md](VALIDATION.md). Analysis 1.3.0 comparison is recorded for the restored copy and the fully reprocessed live library (2,030 activities; 2,022 eligible comparisons; zero pending/failed jobs). Remaining: decide alpine-skiing elapsed/timer policy (wall-clock vs device run time). |
| 4 | Training load and fitness/fatigue/form | done | Method in [ALGORITHMS.md § Training load and fitness](ALGORITHMS.md#training-load-and-fitness-proposed). User confirmed configurable HRR zones, weights 1–5 and 42-/7-day averages on 2026-12-06. Dated settings, versioned jobs/results, daily trends, API/CLI and provisional iPhone chart are implemented and tested synthetically. [TRAINING.md](TRAINING.md) documents inputs; real-device calibration remains with items 2–3. Native settings editing and sport-specific HR profiles remain refinements. |
| 5 | Strava parity checklist from the user's profile | done | Walkthrough of the owner's Strava app and website on 2026-12-08. [PARITY.md](PARITY.md) “Used” column filled; screen-by-screen layout in [UI_SPEC.md](UI_SPEC.md). Social features are out of scope. |
| 6 | Moving time, distance splits, elevation filtering, GAP | done | Analysis 1.3.0 implements moving time/pace, filtered gain/loss, km/mile splits, independent Minetti GAP and bounded aligned chart streams. Validated synthetically and on a restored 1,965-activity library; comparison and threshold sensitivity in [VALIDATION.md](VALIDATION.md). Methods and limitations in [ALGORITHMS.md](ALGORITHMS.md#moving-time-elevation-splits-gap-and-chart-streams-planned). |
| 7 | Activity detail v1 (iPhone first, then web) | in progress | iPhone and web now show headline statistics, km/mile splits, linked charts/track selection, original laps, HRR zones, route history and ranked best/segment efforts. Native full-screen map is implemented. The bounded context API uses stored results and one read snapshot. Remaining: lap sensor/GAP calculation.  [UI_SPEC § 3](UI_SPEC.md#3-activity-detail): MapKit map with track as the header, headline stats, splits, laps, linked charts, zones, segments, best efforts; **⋯ menu with Export track** (GPX default, TCX, original FIT, KML, GeoJSON, CSV) via the iOS share sheet or web download. |
| 8 | Activities list redesign | next | [UI_SPEC § 2](UI_SPEC.md#2-activities-list-strava-you--activities): infinite scroll cards with map preview (or first photo), headline stats, PR count; keyword/sport/date/tag search. |
| 9 | Home screen stat cards | next | [UI_SPEC § 1](UI_SPEC.md#1-home-strava-you--progress): this week + 12-week chart and Progress drill-down (ranges, % vs prior, compare), streak in weeks, training-log dots, fitness, weekly Relative Effort vs usual range, zones, best efforts, monthly cumulative. |
| 10 | Activity photos | next | Add photos from the iPhone photo picker (and from Garmin if the API exposes them); stored content-hashed with thumbnails; swipeable with the map in the activity header and used as the list card image. EXIF location stays private. |
| 11 | Training log and calendar year view | next | [UI_SPEC § 4](UI_SPEC.md#4-training). |
| 12 | Label real repeated routes and segments; measure matching accuracy | next | Spec Gate 3: no false PRs, ≥95% recall on clean traversals. |
| 13 | Power analysis: full power curve, weighted power, FTP history, intensity, power zones | next | The owner rides with a power meter (power best efforts shown on Strava). |
| 14 | Pace zones, performance predictions | later | Depend on GAP; predictions need a documented, honest method. |
| 15 | Garmin edit/deletion reconciliation | later | Run-at-login service and key-expiry warning are done. See [GARMIN.md § Open items](GARMIN.md#open-items). |
| 16 | iPhone app on a physical device over authenticated HTTPS | in progress | Installed on the owner's iPhone (paid developer team, signed by automatic provisioning; team ID passed on the xcodebuild command line, never committed). Server reachable over the owner's Tailscale network on HTTPS port 8766 with the access token. The activity-context/full-screen-map update was installed December 9; launch check was blocked by the locked phone. Remaining: unlock/open and confirm the phone connects. Web track exports send the token. See [MOBILE.md § Private remote access](MOBILE.md#private-remote-access). |
| 17 | Source-revision review, parser session mapping, fuzzy duplicate review, sparse-GPS diagnostics | later | Robustness work listed in PROGRESS.md limitations. |

## Open questions for the user

These come from [SPEC.md § Decisions to resolve](../SPEC.md#decisions-to-resolve-before-implementation). Record answers there.

- ~~Which sports, devices and sensors?~~ From Strava (2026-12-08): mainly trail running, road/mountain cycling and backcountry skiing; Garmin fēnix 7x; heart rate on most activities; power on rides.
- ~~Which Strava screens?~~ Home/You stats, activity list, activity detail with map and photos, GPX export (item 5).
- Strava lists about 16% more activities than Garmin Connect for the same account (activities from other sources or older devices). Decide whether to import a Strava bulk export for the missing ones.
- How many years of history should be imported?
