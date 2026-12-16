# Project handoff

Read `docs/handoff/PROGRESS.md` first, then `docs/ROADMAP.md` (what to do next), `docs/OPERATIONS.md` (running, command line, verification), and the relevant architecture/algorithm document before making changes. `README.md` is written for visitors: keep it short and put operator or agent detail in `docs/`. Skrita is in daily use on the owner's real data; the owner's phone feedback and the roadmap set the priorities.

- Work locally in this repository. Preserve originals and never silently alter personal records to imitate Strava.
- The default/demo data roots are ignored. Do not commit credentials, personal recordings, exported libraries, or backups.
- Garmin sync uses the Personal API; the observed contract and open items are in `docs/GARMIN.md`. The key lives only in the macOS Keychain (`skrita.garmin.personal-api-key`); never read it into logs, files, fixtures, or chat.
- Treat the specification as a target. Document implemented behavior and limitations in the handoff.
- Keep parsing, calculations, persistence, provider networking, and presentation separate.
- Increment parser/calculation/matching versions for semantic changes. Add migrations; do not edit already-applied SQL migrations.
- Use `.venv/bin/python` (Python 3.13 here). Run relevant pytest cases and Ruff after code changes. Keep synthetic fixtures deterministic and independent of user accounts.
- Keep `docs/ROADMAP.md` as the only ordered to-do list and `docs/PARITY.md` current when a Strava-comparable statistic changes status.
- The project is a public GitHub repository (`kainewhouse/skrita`). Assume everything committed is public.
- Record meaningful decisions, exact verification outcomes, remaining work, and running-process details in `docs/handoff/PROGRESS.md` before yielding. Do not store secrets in progress logs.
- The user's standing delegation/model policy still applies; this file adds no model-routing authorization or exceptions.
