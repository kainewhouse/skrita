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

Other commands: `garmin sync [--full] [--retry-failed] [--no-process]` runs one pass now, `garmin status` shows the last check, errors, key expiry and counts, `garmin compare` compares Skrita's results with Garmin's summaries, `garmin changes` lists differences found in Garmin (see Edits and deletions), `garmin disconnect` stops polling. `serve --no-garmin` and `worker --no-garmin` disable polling for one run.

When the key expires or is deleted, status shows "Garmin key rejected or expired; create a new key" and polling backs off for six hours. Repeat steps 1–2 (the `-U` flag replaces the stored key).

## Behavior

- **Polling.** The Personal API is pull-only (no webhooks). A background thread checks every 15 minutes using wall-clock time, so a check runs as soon as the Mac wakes. A sleeping or powered-off Mac cannot check; an always-on host would remove that gap.
- **Discovery.** The activity list is read newest first. Incremental checks stop three days before the newest start time already seen (the overlap catches activities that sync late). Activities already imported are skipped by Garmin activity ID. Manual (no-file) activities are skipped.
- **Download.** Each original file is stored unchanged and processed like any other import. Recent activities are FIT; old uploads (for example 2014) arrive as TCX or GPX.
- **Failures.** Rejected keys, rate limits, and network errors stop the pass without advancing the checkpoint; the next pass resumes. A single activity that cannot be downloaded is recorded in `provider_failures` and retried on later passes, up to three attempts, then skipped until `garmin sync --retry-failed`.
- **Garmin summaries.** Every listed activity's Garmin summary is stored in `provider_summaries` as a validation reference (`garmin compare`).
- **Edits and deletions in Garmin** are reported, never applied by themselves. See the next section. Already-imported activities are never re-downloaded, and a Garmin deletion never removes the local original.

## Edits and deletions in Garmin

Skrita compares Garmin's list with the library and shows differences for the owner to accept or ignore. It never changes an activity on its own. Names are not compared.

| Kind | When it is reported | Accept does |
| --- | --- | --- |
| `deleted` | An imported activity is missing from a complete read of Garmin's list. | Moves the activity to the deleted list (reversible). The original file is kept. |
| `sport` | Garmin's activity type is clearly a different sport than Skrita's current sport. | Sets Skrita's sport to Garmin's, where Skrita has a matching sport. |
| `edited` | Garmin's start time, distance (more than 10 m or 0.5%) or duration (more than 5 s or 0.5%) changed after import. | Nothing. It only clears the report. |

- **Where it runs.** Every 15-minute check already reads the newest page of the list, so `sport` and `edited` are checked there. A complete read of the whole list runs once every 7 days and with `garmin sync --full`. It runs after new activities are imported, waits two seconds between pages, requests list pages only (no downloads), and stops if "Sync now" is pressed.
- **Failures.** A rate limit or error during the complete read is logged and retried after two hours or the `Retry-After` time. It never fails the activity sync. A deletion is judged only after every page was read.
- **Safety check.** Deletions are not reported if the list is empty, or if more than five imported activities (or 5%, whichever is larger) are missing at once. That looks like a Garmin problem, not a real clean-up, and a warning is logged.
- **Sport families.** Only clearly different families are reported: running, cycling, alpine skiing and snowboarding, cross-country skiing, walking and hiking (one family), swimming, rowing, snowshoeing and motorcycling. Variants inside a family agree (for example trail running with running, mountain biking with cycling, backcountry skiing with alpine skiing). Unknown or mixed types (`other`, `multi_sport`, `transition`, training) are never reported. Motorcycling is reported but Skrita has no such sport, so there is nothing to accept; keep it or change the sport by hand.
- **Open and closed.** A report closes itself when it is no longer true (the activity is listed again, the sports agree, an edit is reverted). An ignored report stays closed unless the difference changes. For an edit, "before" stays the value at import, so several edits show as one report.
- **Where to look.** Settings, Garmin Connect card, `skrita garmin changes`, `GET /api/garmin/changes`. The Garmin status has an `open_changes` count.

```sh
.venv/bin/skrita --data-dir data/personal garmin changes
.venv/bin/skrita --data-dir data/personal garmin changes --accept 123456 --kind deleted
.venv/bin/skrita --data-dir data/personal garmin changes --ignore 123456 --kind sport
```

## Data archive

Skrita keeps everything the Personal API reports, exactly as received (table `garmin_data`, gzip JSON, included in backups). Read-only views select specific fields from the local copy. The original payload stays available for other uses. `src/skrita/garmin_archive.py` lists the data sets; they are all data endpoints in Garmin's [API reference](https://developer.garmin.com/gc-developer-program/personal/swagger-docs/) (OpenAPI 1.0.0, read 2026-12-15) except `weight/all`, which overlaps the weight range. Activity summaries and original files are stored separately, as above.

| Kind | Data sets |
| --- | --- |
| Account | heart-rate zones, profile settings, activity types |
| 28-day windows | daily summaries, steps, stress, hydration, weight, weight goals, sleep summaries, Body Battery, HRV summaries, VO2 max, wellness activities |
| Per day | sleep, all-day heart rate, HRV readings, SpO2, fitness age, user summary, food logs, menstrual cycle (two endpoints) |
| Per activity | activity detail, workouts |

- **Order.** Account data and the last eight days first, then history, newest first. Older per-day data is requested only for days that Garmin's daily summaries list.
- **Pace.** 30 requests per 15-minute check, two seconds apart, so full history takes roughly one to two weeks of uptime. On 2026-12-15 Garmin answered 429 after about 100 requests in 35 seconds, and that also blocked the token request the activity sync needs. After a 429 the archive waits two hours. A "Sync now" request interrupts the batch.
- **Unused features.** If a per-day data set has no content (204) for all of the last eight days, its history is not requested.
- **Refresh.** Days and windows are refreshed every 12 hours until seven days after they end. Account data is refreshed every 12 hours; activity data is fetched once.
- **Retries.** The archive retries individual 5xx failures after two hours and other refusals after 30 days. HTTP 429, HTTP 503, 5xx with `Retry-After` and empty HTTP 200 responses interrupt the batch for backoff. Three consecutive rejections for one dataset defer its remaining keys for this batch. The batch then reports incomplete. Steps and stress use 28-day windows because 31 days returned 400.
- **Retention.** If a request is refused or returns no body, its status and attempt date change and the previous payload survives. New trend and activity views require a current HTTP 200. The CLI can still inspect retained content. A retained payload prevents a later 204 from counting as evidence that a feature is unused.
- **Commands.** `garmin archive [--limit N]` fetches a batch now, `garmin data` shows what is stored, and `garmin data --dataset sleep --key 2026-12-01` prints one response.

Known limit: the API has no endpoint for photos, courses, gear, training status, race predictions or FTP. FTP is read from activity files instead.

## Observed API contract (live account, 2026-12-08)

Host `https://personal.connectapi.garmin.com`. Code: `src/skrita/providers/garmin.py`, scheduler `src/skrita/sync.py`, Keychain access `src/skrita/secrets.py`.

| Call | Observed behavior |
| --- | --- |
| `POST /personalapitoken-service/personal-api/personal-api-key/token` with `Authorization: ApiKey <key>` | 200, `text/plain` JWT (about 24 h). A wrong key gives 401 with an empty body. A missing header gives 400. |
| `GET /activitylist-service/activities/search/activities?start=<offset>&limit=<n>` with `Authorization: Bearer <token>` | JSON array, newest first, with Garmin's summary fields (`activityId`, `beginTimestamp`, distance, duration, HR zones, training load, and more). Offsets of 10,000 or more return 400. |
| `GET /usersummary-service/v2/dailysummaries?startDate=&endDate=` | `data` array per calendar day, up to 365 days at a time (732 returns 400). `heartRate.restingValue` is absent when the watch was not worn. |
| `GET /download-service/files/activity/<activityId>` | `application/x-zip-compressed` containing one file: `<id>_ACTIVITY.fit`, or for old uploads `<id>_UNKNOWN.tcx`. |

The test account had about 2,024 activities, back to January 2014. Activity downloads at four requests per second hit no limit; the data archive did (see above). None is documented.

Public references: [Garmin program overview](https://developer.garmin.com/gc-developer-program/overview/), [Personal API](https://developer.garmin.com/gc-developer-program/personal/personal-api/), [Personal FAQ](https://developer.garmin.com/gc-developer-program/personal/personal-faq/).

## Open items

- Check whether personal-key FIT files include fields Garmin strips from partner files (for example VO2 max, recovery time).
- A mass deletion in Garmin above the safety limit is not reported, and there is no override yet.

## Fallbacks

If the Personal API becomes unavailable: Intervals.icu (an official Garmin partner) receives activities automatically and offers original-file downloads with a personal key. Unofficial Garmin Connect login libraries are not used; they are deprecated and broke in March 2026.

Never commit keys, tokens, account identifiers, or personal recordings. Sanitize any live response before using it as a fixture.

## What the iPhone uses

The local provider listing supplies sport labels. Only recognized subtypes within the effective sport family refine the activity card. The older `motorcycling_v2` key can raise a sport review item on a new listing. It has no automatic replacement sport.

Activity details use an allowlist in `garmin_context.py`. A single-session import can receive run/walk/stand and ski/lift totals, training effects and load, potential stamina, sensor temperature, Body Battery change, running dynamics, bike metrics, lengths, SWOLF or strength totals. Values come from the detail summary first and the listing where compatible. Parent totals are withheld from individual multisport sessions. The archive can predate subsequent Garmin edits. Missing data and unequal sensor coverage limit comparisons.

Daily views use daily, sleep and HRV summary windows. No new credential, polling schedule or external request is needed. A backcountry split can remain in ascent mode through a descent, so Skrita estimates sustained vertical legs separately. See [terrain and trends](ALGORITHMS.md#terrain-legs-100) and [iPhone usage](MOBILE.md#garmin-insights).
