# Garmin integration handoff

## What works now

The provider-neutral synchronization contract is implemented and tested in `providers/base.py`. A source page supplies stable remote IDs and original file names; downloads go through exactly the same archive/queue/parse pipeline as manual imports. A failed download does not advance the cursor; replay produces no duplicates. Invalid recordings remain archived with visible failed jobs.

`providers/garmin.py` includes a token exchange scaffold with in-memory caching, expiry margin, authorization/reconnect errors, transient error classification, numeric Retry-After handling, and redacted errors. Mock HTTP tests exercise these behaviors. This client is not enabled by the UI or worker and has never called the user's account.

**Garmin activity discovery/download is deliberately unimplemented and raises `GarminNotConfigured`.** The settings screen reports this honestly. Folder watching is functional but is not Garmin Connect automatic synchronization.

## Verified public facts and unresolved contracts

Public documentation checked December 6, 2026:

- [Personal API page](https://developer.garmin.com/gc-developer-program/personal/personal-api/) documents creation of a personal key and a POST to `https://personal.connectapi.garmin.com/personalapitoken-service/personal-api/personal-api-key/token` with `Authorization: ApiKey …`.
- [Program overview](https://developer.garmin.com/gc-developer-program/overview/) advertises personal JSON/FIT activity data with pull delivery.
- [Personal FAQ](https://developer.garmin.com/gc-developer-program/personal/personal-faq/) describes token/key lifetime behavior.
- [Swagger documentation](https://developer.garmin.com/gc-developer-program/personal/swagger-docs) is dynamically rendered; endpoint-level content was not available from the public text retrieval used in research.

The token client's conventional `access_token` / `expires_in` JSON fields are an explicitly unverified response contract. A different response fails with a descriptive error instead of guessing. Discovery URL/method, filters, pagination, FIT download path, content type, history coverage, rate limits, account availability, terms, and cost have not been established for this account. No unauthenticated endpoint guessing or unofficial Connect scraping was added.

## Bulk history import

Historical activities can be loaded now from Garmin's personal data export, without the Personal API. This is a one-time backfill; it does not satisfy the automatic-sync gate.

1. The user requests the export from their Garmin account's data management page (**Export Your Data**). Garmin emails a download link when it is ready, which can take days.
2. Download and unpack it outside the repository. Expect nested ZIP archives. The importer does not unpack ZIP or `.fit.gz` files, so unpack every nested archive first.
3. Inspect the unpacked structure before importing, and record in this section which folders hold original activity FIT files. This has not been verified against a real export yet.
4. Import into the personal library, never the demo library:

   ```sh
   .venv/bin/skrita --data-dir data/personal init
   .venv/bin/skrita --data-dir data/personal import /path/to/unpacked/activity/files
   .venv/bin/skrita --data-dir data/personal status
   ```

5. Check failed imports with `status` and the Imports view. Content hashing makes re-running the same import safe.
6. Take a backup once the import succeeds.

Never commit the export, the personal library, or fixtures derived from it.

## Next implementation sequence

1. Obtain the actual official OpenAPI specification or inspect the authenticated documentation with the user. Record endpoint schemas and applicable account terms without storing secrets in the repository.
2. Add an OS secret-store adapter (macOS Keychain/keyring or equivalent). The token client already takes a key callback; do not put a key into `Settings`, a URL, a frontend bundle, an activity export, or job payload.
3. Have the user create/enter a key locally. Any required account agreement/credential creation is a user step. Do not ask them to paste a key into chat.
4. Confirm token fields and expiry, then implement `GarminProvider.discover` and `download` using verified endpoints and stable account/activity identity. Download with a streaming byte limit, no credential-bearing redirects to other origins, and validated content type/format.
5. Add one serialized poller per account. Persist next-poll time, reconnect state, last success, retry/backoff, and cursor. Honor both numeric and HTTP-date Retry-After. Handle 401 refresh once, expired/revoked keys, 429, 5xx, timeouts, partial responses, pagination, and cursor replay. Do not retry authorization errors indefinitely.
6. Determine how to run initial history import and overlapping incremental discovery. Keep a separate reconciliation policy for provider edits/deletions. Current changed-content IDs require review; provider deletions must never automatically remove originals.
7. Test against approved account data: a recent FIT download, a normal new device-to-Connect sync while browser is closed, application restart, offline period, and host sleep/wake. Measure latency and backfill completeness.
8. Update `PROGRESS.md`, `RESEARCH.md`, and the UI status only with observed results. Gate 1 passes only when an actual newly synced activity arrives automatically.

## Acceptance test matrix to extend

| Case | Existing coverage | Needed for real connector |
| --- | --- | --- |
| Page failure and replay | Fake provider test | Real pagination semantics |
| Duplicate identity/content | End-to-end database tests | Actual Garmin ID stability |
| Key exchange/cache/errors | HTTP mock tests | Actual token JSON/lifetime |
| Credentials | Callback interface only | Keychain storage and reconnect UX |
| New activity downloads | Manual/inbox FIT path | Real list/download and scheduled polling |
| Rate limits | Numeric auth Retry-After | Activity endpoints + HTTP-date + scheduler persistence |
| Modified recording | Explicit conflict | Revision review/activation and recalculation |
| Deletion | Local tombstones | Confirm remote deletion policy and reconciliation |
| Historical coverage | Batch file imports | Account API history and export structure |
| Sleep/offline | Durable file/job recovery | Live provider catch-up and latency measurement |

Fixtures for live Garmin contracts should be sanitized before committing. Never include actual tokens, user identifiers, precise personal tracks, or medical/fitness records without an explicit approved fixture policy.
