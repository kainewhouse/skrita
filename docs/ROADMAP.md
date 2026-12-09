# Roadmap

The single ordered list of what to build next. README.md and PROGRESS.md link here instead of keeping their own lists. Update the status column when work starts or finishes; record the detail of finished work in PROGRESS.md.

Status values: **next**, **in progress**, **blocked** (with the blocker), **done**.

| # | Item | Status | Detail |
| --- | --- | --- | --- |
| 1 | Rename to Skrita | done | Package, CLI, API header, environment variables and iOS project renamed. Stable-ID namespace intentionally unchanged. The local checkout folder may still be `not-strava`. |
| 2 | Import real history from a Garmin data export | next, needs the user | Request the export, unpack it, batch import. See [GARMIN.md § Bulk history import](GARMIN.md#bulk-history-import). Unblocks every real-data gate below. |
| 3 | Compare imported values with Garmin's own summaries | blocked on 2 | Spec Gate 2. Record differences and their causes in [VALIDATION.md](VALIDATION.md). |
| 4 | Training load and fitness/fatigue/form | done | Method in [ALGORITHMS.md § Training load and fitness](ALGORITHMS.md#training-load-and-fitness-proposed). User confirmed configurable HRR zones, weights 1–5 and 42-/7-day averages on 2026-12-06. Dated settings, versioned jobs/results, daily trends, API/CLI and provisional iPhone chart are implemented and tested synthetically. [TRAINING.md](TRAINING.md) documents inputs; real-device calibration remains with items 2–3. Native settings editing and sport-specific HR profiles remain refinements. |
| 5 | Strava parity checklist from the user's profile | next, needs the user | Fill [PARITY.md](PARITY.md) with every stat the user's Strava profile shows, then reorder this roadmap by what they use most. |
| 6 | Moving time, distance splits, elevation filtering | next | Spec P0 items not yet implemented. Document methods in ALGORITHMS.md first. |
| 7 | Activity detail UI: map and linked charts | next | Spec P0. Choose a map tile provider and its terms first. |
| 8 | Garmin automatic sync | blocked on Garmin API access | Spec Gate 1. Plan in [GARMIN.md](GARMIN.md#next-implementation-sequence). |
| 9 | Label real repeated routes and segments; measure matching accuracy | blocked on 2 | Spec Gate 3: no false PRs, ≥95% recall on clean traversals. |
| 10 | Power analysis: full power curve, weighted power, FTP history, intensity | after 4 | Only if the user rides with a power meter. |
| 11 | iPhone app on a physical device over authenticated HTTPS | later | See [MOBILE.md](MOBILE.md). |
| 12 | Source-revision review, parser session mapping, fuzzy duplicate review, sparse-GPS diagnostics | later | Robustness work listed in PROGRESS.md limitations. |

## Open questions for the user

These come from [SPEC.md § Decisions to resolve](../SPEC.md#decisions-to-resolve-before-implementation). Record answers there.

- Which sports, Garmin devices and sensors (heart-rate strap, power meter) matter?
- Which Strava screens and stats are used most? (Item 5 answers this.)
- How many years of history should be imported?
