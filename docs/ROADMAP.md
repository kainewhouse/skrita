# Roadmap

The single ordered list of what to build next. README.md and PROGRESS.md link here instead of keeping their own lists. Update the status column when work starts or finishes; record the detail of finished work in PROGRESS.md.

Status values: **next**, **in progress**, **blocked** (with the blocker), **done**.

| # | Item | Status | Detail |
| --- | --- | --- | --- |
| 1 | Rename to Skrita | done | Package, CLI, API header, environment variables and iOS project renamed. Stable-ID namespace intentionally unchanged. The local checkout folder may still be `not-strava`. |
| 2 | Automatic Garmin sync and history backfill | done | Personal API key in Keychain, `skrita garmin connect`, 15-minute polling plus **Sync now** (web button, iPhone button, `POST /api/garmin/sync`), full-history backfill (FIT, plus TCX/GPX for old uploads). Runs at login (`skrita service install`), warns 14 days before the recorded key expiry (`garmin key-expiry`). See [GARMIN.md](GARMIN.md). Remaining: Gate 1 latency — `garmin status` reports `newest_activity_end_to_stored_minutes` after the next routinely synced activity; record it in VALIDATION.md. |
| 3 | Compare imported values with Garmin's own summaries | in progress | `skrita garmin compare` exists; Garmin summaries are stored per activity. Parser 1.1.0 / analysis 1.2.0 fixed elapsed (0.5% → 96% within 2 s) and gap distance; results in [VALIDATION.md](VALIDATION.md). Remaining: rerun on the full reparsed library once backfill finishes; decide alpine-skiing elapsed/timer policy (wall-clock vs device run time). |
| 4 | Training load and fitness/fatigue/form | done | Method in [ALGORITHMS.md § Training load and fitness](ALGORITHMS.md#training-load-and-fitness-proposed). User confirmed configurable HRR zones, weights 1–5 and 42-/7-day averages on 2026-12-06. Dated settings, versioned jobs/results, daily trends, API/CLI and provisional iPhone chart are implemented and tested synthetically. [TRAINING.md](TRAINING.md) documents inputs; real-device calibration remains with items 2–3. Native settings editing and sport-specific HR profiles remain refinements. |
| 5 | Strava parity checklist from the user's profile | next, needs the user | Fill [PARITY.md](PARITY.md) with every stat the user's Strava profile shows, then reorder this roadmap by what they use most. |
| 6 | Moving time, distance splits, elevation filtering | next | Spec P0 items not yet implemented. Document methods in ALGORITHMS.md first. |
| 7 | Activity detail UI: map and linked charts | next | Spec P0. Choose a map tile provider and its terms first. |
| 8 | Garmin edit/deletion reconciliation | later | Run-at-login service and key-expiry warning are done. See [GARMIN.md § Open items](GARMIN.md#open-items). |
| 9 | Label real repeated routes and segments; measure matching accuracy | next | Spec Gate 3: no false PRs, ≥95% recall on clean traversals. |
| 10 | Power analysis: full power curve, weighted power, FTP history, intensity | after 4 | Only if the user rides with a power meter. |
| 11 | iPhone app on a physical device over authenticated HTTPS | in progress | Server is reachable over the user's private Tailscale network with a token (web UI prompts for it). Device install blocked until Xcode has the user's Apple account signed in. See [MOBILE.md § Private remote access](MOBILE.md#private-remote-access). Web download links do not send the token yet. |
| 12 | Source-revision review, parser session mapping, fuzzy duplicate review, sparse-GPS diagnostics | later | Robustness work listed in PROGRESS.md limitations. |

## Open questions for the user

These come from [SPEC.md § Decisions to resolve](../SPEC.md#decisions-to-resolve-before-implementation). Record answers there.

- Which sports, Garmin devices and sensors (heart-rate strap, power meter) matter?
- Which Strava screens and stats are used most? (Item 5 answers this.)
- How many years of history should be imported?
