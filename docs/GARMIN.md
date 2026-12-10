# Garmin Connect sync

Skrita imports activities automatically from Garmin Connect through Garmin's **Personal API**: watch → Garmin Connect → Skrita, with no manual file handling. It runs alongside any existing Garmin → Strava upload.

## Setup (once per library)

1. Create a Personal API key in Garmin Connect's web settings (Personal API Key page; you accept Garmin's terms and choose an expiry of up to 365 days). Never paste the key into chat, a config file, or the repository.
2. Store it in the macOS Keychain. Copy the key to the clipboard, then:

   ```sh
   security add-generic-password -a "$USER" -s skrita.garmin.personal-api-key -U -w "$(pbpaste)"
   pbcopy < /dev/null
   ```

3. Connect the library. This verifies the key and enables polling for this library only, so the demo library never pulls personal data:

   ```sh
   .venv/bin/skrita --data-dir data/personal garmin connect
   ```

4. Run the server for that library at login, so sync does not depend on an open terminal:

   ```sh
   .venv/bin/skrita --data-dir data/personal service install   # default port 8766
   .venv/bin/skrita --data-dir data/personal service status
   ```

   This installs a LaunchAgent (`~/Library/LaunchAgents/local.skrita.server.plist`) that runs `serve` in your login session, restarts it if it exits, and logs to `<library>/logs/server.log`. It runs at the standard process priority: the background priority throttled interactive API requests. `service uninstall` removes it. Alternatively run `serve` or `worker` by hand. The server checks Garmin every 15 minutes. The first check backfills the full history; later checks fetch only new activities.
5. Record the key's expiry date so Skrita can warn 14 days ahead (Garmin does not report it through the API):

   ```sh
   .venv/bin/skrita --data-dir data/personal garmin key-expiry --expires-on 2027-12-08
   ```

Other commands: `garmin sync [--full] [--retry-failed] [--no-process]` runs one pass now, `garmin status` shows the last check, errors, key expiry and counts, `garmin compare` compares Skrita's results with Garmin's summaries, `garmin disconnect` stops polling. `serve --no-garmin` and `worker --no-garmin` disable polling for one run.

When the key expires or is deleted, status shows "Garmin key rejected or expired; create a new key" and polling backs off for six hours. Repeat steps 1–2 (the `-U` flag replaces the stored key).

## Behavior

- **Polling.** The Personal API is pull-only (no webhooks). A background thread checks every 15 minutes using wall-clock time, so a check runs as soon as the Mac wakes. A sleeping or powered-off Mac cannot check; an always-on host would remove that gap.
- **Discovery.** The activity list is read newest first. Incremental checks stop three days before the newest start time already seen (the overlap catches activities that sync late). Activities already imported are skipped by Garmin activity ID. Manual (no-file) activities are skipped.
- **Download.** Each original file is stored unchanged and processed like any other import. Recent activities are FIT; old uploads (for example 2014) arrive as TCX or GPX.
- **Failures.** Rejected keys, rate limits, and network errors stop the pass without advancing the checkpoint; the next pass resumes. A single activity that cannot be downloaded is recorded in `provider_failures` and retried on later passes, up to three attempts, then skipped until `garmin sync --retry-failed`.
- **Garmin summaries.** Every listed activity's Garmin summary is stored in `provider_summaries` as a validation reference (`garmin compare`).
- **Edits and deletions in Garmin** are not reconciled. Already-imported activities are never re-downloaded, and a Garmin deletion never removes the local original.

## Observed API contract (live account, 2026-12-08)

Host `https://personal.connectapi.garmin.com`. Code: `src/skrita/providers/garmin.py`, scheduler `src/skrita/sync.py`, Keychain access `src/skrita/secrets.py`.

| Call | Observed behavior |
| --- | --- |
| `POST /personalapitoken-service/personal-api/personal-api-key/token` with `Authorization: ApiKey <key>` | 200, `text/plain` JWT (about 24 h). A wrong key gives 401 with an empty body. A missing header gives 400. |
| `GET /activitylist-service/activities/search/activities?start=<offset>&limit=<n>` with `Authorization: Bearer <token>` | JSON array, newest first, with Garmin's summary fields (`activityId`, `beginTimestamp`, distance, duration, HR zones, training load, and more). Offsets of 10,000 or more return 400. |
| `GET /download-service/files/activity/<activityId>` | `application/x-zip-compressed` containing one file: `<id>_ACTIVITY.fit`, or for old uploads `<id>_UNKNOWN.tcx`. |

The test account had about 2,024 activities, back to January 2014. No rate limit was hit at four requests per second; none is documented.

Public references: [Garmin program overview](https://developer.garmin.com/gc-developer-program/overview/), [Personal API](https://developer.garmin.com/gc-developer-program/personal/personal-api/), [Personal FAQ](https://developer.garmin.com/gc-developer-program/personal/personal-faq/).

## Open items

- Measure end-to-end latency for a newly recorded activity (watch sync to Skrita) and confirm Gate 1 in SPEC.md.
- Compare Garmin's list summaries with Skrita's results (roadmap item 3). Garmin's summaries are a ready-made reference.
- Check whether personal-key FIT files include fields Garmin strips from partner files (for example VO2 max, recovery time).
- Reconcile activities edited or deleted in Garmin after import.

## Fallbacks

If the Personal API becomes unavailable: Intervals.icu (an official Garmin partner) receives activities automatically and offers original-file downloads with a personal key. Unofficial Garmin Connect login libraries are not used; they are deprecated and broke in March 2026.

Never commit keys, tokens, account identifiers, or personal recordings. Sanitize any live response before using it as a fixture.
