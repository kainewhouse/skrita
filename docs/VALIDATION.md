# Foundation validation record

All automated fixtures and the demo are synthetic. The explicitly labelled restored-library comparisons below use private real recordings; only aggregate results are published. Garmin is a reference, not ground truth.

## Test coverage

The local suite has **289 passing Python tests** on macOS / Python 3.13.5 (December 15, 2026), plus 40 Swift core tests and 9 simulator tests. The test files are organized by behavior:

- `test_parsers.py`: GPX sensors, untimed geometry, track boundaries, unsafe/invalid XML, naive timestamps, actual SDK-encoded multi-session FIT, late/corrupt FIT session timestamps, records outside the device elapsed total, corrupt FIT CRC, TCX laps and indoor data.
- `test_analysis.py`: time weighting, measured zeros, missing values, timer pauses, known-speed records, power integrals, gap exclusion, recorded distance across gaps, distance resets, unknown sports, and implausible running GPS jumps.
- `test_activity_stats.py`: exact split boundaries and partials, moving thresholds and short stops, GPS jitter, timer clipping/overlap, odometer gaps, elevation spike filtering and hysteresis, missing elevation/HR, Minetti slopes/clamping, chart bounds/alignment/line breaks, authentication, and list/detail payload separation.
- `test_matching.py`: directed routes, separated parallel paths, interpolated segment gates, stops, shortcuts, two laps, reverse traversal, gaps, sparse review-only timing, incomplete start/finish coverage, and offset sample interpolation.
- `test_pipeline.py`: complete import/analysis/matching path, content deduplication, backfill/rebuild, corrupt-original retention, and tombstones.
- `test_operations.py`: backup/restore, manifest path validation, queue ownership/concurrency/recovery, bounded retries, running-job rerun races, stable inbox watching, definition versioning, changed-source conflicts, persistent review decisions, stale-match cleanup, and corruption diagnostics.
- `test_metadata.py`: reversible edits, conflict/no-op behavior, stale worker guards, successful decode history, safe session-layout rejection, review/tombstone persistence and backup of historical streams.
- `test_access.py` / `test_migrations.py`: private token files, authenticated API boundaries, refused unsafe network binding, existing-library migrations and baseline provenance.
- `test_training.py`: exact HRR zone boundaries, below-zone versus missing HR, coverage thresholds without extrapolation, timer-event union, unlocated pauses, date/timezone profile choice, invalid settings, exact daily recurrence/window initialization, incomplete/rest/warm-up behavior, settings revision conflicts, stale-result suppression, metadata/deletion/reparse and backup persistence.
- `test_providers.py`: failed page replay/checkpoint behavior and mocked Garmin token/cache/error classification. These are contract tests, not live Garmin validation.
- `test_export.py`: GPX/TCX export round-tripped through Skrita's parsers (count, time, coordinates, elevation, HR, cadence, TCX power), KML/GeoJSON/CSV structure, filename sanitization, API headers, 404/409, and token enforcement.
- `test_api.py`: uploads, processing, metadata/stream/original/canonical export, segment history, records, delete/restore, timezone validation, empty sport-filter regression, trusted hosts, cross-origin writes, and bounded uploads.

Ruff lint, Ruff formatting, and JavaScript syntax checks accompany the test suite. One upstream Starlette warning deprecates its HTTPX test-client integration; it does not currently fail tests. A future dependency refresh can adopt the replacement after checking compatibility.

## Garmin summary comparison — December 8, 2026

`skrita garmin compare` was run on a restored copy of the owner's library (not the live library) before and after parser 1.1.0 / analysis 1.2.0. Only aggregate results are recorded here; recordings and identifiers stay private. Garmin's values are a reference, not ground truth. Before: 467 compared activities; after: 473 (six more completed analysis after a route-resampling crash was fixed).

| Metric | Within tolerance before → after | Median Skrita − Garmin before → after | p95 abs. difference before → after |
| --- | --- | --- | --- |
| Elapsed (2 s) | 0.5% → 96.4% | +69 s → 0.0 s | 885 s → 1.5 s |
| Distance (max(1 m, 1%)) | 94.0% → 94.9% | −0.40 m → 0.00 m | 174 m → 121 m |
| Timer (2 s) | 96.3% → 96.6% | 0.0 s → 0.0 s | 1.6 s → 1.6 s |
| Ascent / average HR | unchanged (100% / 99.6%) | | |

Findings:

- Garmin `elapsedDuration` equalled the FIT session `total_elapsed_time` for every compared FIT activity. The session `timestamp` (save time) matched the activity end in under 1% of files; using it had added the stop-to-save delay. One summary-only file carried a session timestamp a century in the future.
- Remaining elapsed differences: alpine skiing, where the device total omits lift time that is still recorded (Skrita keeps wall-clock time), and activities whose last record or timer stop is 2–6 s after `start + total_elapsed_time`.
- Remaining distance differences: in 22 of 24, the shortfall equals the recorded distance in implausible-speed intervals (GPS glitches, or vehicle travel recorded as hiking/running) that the device total includes and Skrita excludes by design. The others are a distance-stream reset (GPS fallback) and an old TCX whose odometer was already non-zero at the first point.
- Recorded distance across gaps longer than 30 s (smart recording) was previously dropped; it now counts toward totals but never joins best-effort windows. Activities flagged `partial_distance_coverage` fell from about half of the library to ten.
- Remaining timer differences are mostly alpine skiing, where Garmin's timer events do not reconstruct the device's run-based timer total, plus 2–11 s differences in a few files.

## Garmin summary comparison — December 16, 2026

`skrita garmin compare` on the whole live library: 2,026 activities with a Garmin summary.

| Metric | Within tolerance |
| --- | --- |
| Distance (max(1 m, 1%)) | 98.3% |
| Elapsed (2 s) | 97.3% |
| Timer (2 s) | 97.4% |
| Moving time (different methods) | 86.2%; median absolute difference 68 s |

- **Two activities were about 18 hours too long.** In both, the watch clock jumped forward by 65,535 s (2^16 − 1) during recording while the session's own totals did not. Parser 1.2.0 removes such a jump only when the file's totals disprove it ([ALGORITHMS.md](ALGORITHMS.md)). Elapsed and timer then equal the device totals. No other file in the library is affected.
- **Alpine skiing.** Timers now match. Garmin's elapsed time leaves out lift rides in nearly all resort-skiing files; Skrita keeps wall-clock time.
- **Multisport.** Garmin's summary covers the whole event and Skrita stores each leg, so those differ by design.
- **Sync latency.** A routinely synced run was stored 4.8 minutes after it ended.

## Pace zones and predictions — December 16, 2026

702 real runs measured, with no crash. Left out: 4 without distance, 2 with invalid timestamps, 9 with impossible speeds. Garmin's data holds no threshold pace or race prediction, so there is no reference to compare with. Before the steep limit, flat-equivalent speed was a median 9% and, at the 90th percentile, 57% faster than Garmin's grade-adjusted speed, almost entirely on steep hikes; this is why the limit exists. Predictions have not been checked against a race.

## Synthetic performance sample

Command: `.venv/bin/python scripts/benchmark.py`

Machine/environment reported by Python: `macOS-26.5.1-arm64-arm-64bit-Mach-O`, Python `3.13.5`. Two-hour activity sampled every second, 7,201 points. One reference route and one segment. A single run produced:

| Operation | Seconds |
| --- | ---: |
| First archive, decode, statistics, records, route creation | 0.244 |
| Segment creation/history recalculation | 0.195 |
| Second import including repeated-route and segment matching | 0.302 |

The run finished with zero failed jobs, one route group, and two segment efforts. This establishes that the basic path is fast for a simple synthetic recording. It does not benchmark real FIT complexity, noisy tracks, large histories, hundreds of segments, cold disks, or concurrent workloads.

## Browser inspection

The local app was opened using the in-app browser at `http://127.0.0.1:8765` with the fictional `data/demo` library. Observed Overview totals, personal records, a repeated route with three activities, matched segment times of 190/200/220 seconds, activity detail, sensor summaries, and SVG track outline. No browser console errors were observed in that pass.

The first browser pass found that the UI submitted an empty sport query while the API interpreted it as an actual filter; the API now normalizes an empty sport to no filter, with a regression test. The final browser pass verified that All sports lists all three demo activities, filtering and restoring the selection works, and the overview still shows the expected totals. No console errors/warnings were returned. The local demo tab was left open.

## Remaining acceptance gates

Live Garmin import, remote CI on Python 3.12–3.14, and a physical iPhone over private HTTPS are in use since this list was written. Still open:

- Measured delay from watch sync to Skrita for a new activity.
- Device-value comparisons on representative user files, including pauses, multisport transitions, and older FIT variants.
- Labeled real route/segment validation, separate tuning and holdout recordings, and measured false-positive/recall rates.
- History-size benchmarks, memory limits, worker restart during genuinely long calculations, and production migration/backup exercises.
- Full accessibility/responsive UI testing.

## iPhone and training integration — December 6, 2026

- Native Foundation suite: **6 tests passed**, including the actual Swift-to-Python HTTP contract with `SKRITA_TEST_URL=http://127.0.0.1:8765`. Training DTO/fixture decoding and live series/segment data were exercised.
- Xcode simulator test action: **1 hosted Keychain test + 2 UI tests passed** on the dedicated iPhone 17 Pro / iOS 26.5 simulator. It verified credential create/read/rotate/delete, fictional demo navigation including the Training chart, live synthetic backend connection, and app relaunch.
- The earlier unsigned simulator run failed because Keychain access was unavailable. A screenshot confirmed the credential error. Simulator commands now use local ad-hoc signing (`CODE_SIGN_IDENTITY=-`); no Apple account is involved. First-launch bundled demo loading no longer depends on credentials.
- Current test result bundle is in ignored `mobile/ios/DerivedData/Logs/Test/Test-Skrita-2026.12.06_22-47-33--0700.xcresult`; build/test logs are `/tmp/skrita-ios-build.log` and `/tmp/skrita-ios-tests.log`. These temporary files may disappear; durable results are recorded here.
- The synthetic training demo's three loads are approximately 20, 22 and 19; the first day's fitness is 20/42, fatigue 20/7 and form 0. These are fabricated inputs, not personal physiology or a Garmin comparison.
- CLI backup/verification/restore passed with seven manifested files; doctor reported three originals/streams, no FK errors and no failed jobs. Training settings and the full daily series matched the restored library exactly.
- Ruff lint/format (40 Python files) and JavaScript syntax checks passed. One known upstream Starlette HTTPX deprecation warning remains. Xcode emits nonfunctional AppIntents metadata and simulator accessibility/measurement diagnostics; tests completed successfully.

Physical-device signing/networking, real HTTPS trust, Files-provider uploads, accessibility, background operation, real device HR/pause comparisons and sport-specific profiles are not validated by these simulator/synthetic checks.


## Activity statistics 1.3.0 — December 8, 2026

Validation used a new backup/restore copy, never threshold experiments on the active personal library. Its queued snapshot work was drained first: **1,965 activities**, all analyzed at 1.3.0, **zero failed or pending jobs** after the final rebuild. **1,957** single-session, provider-linked activities were eligible for comparison; per-metric counts differ when inputs are missing. `compare_garmin` now includes moving time and filtered elevation, while keeping the device ascent comparison. Public results contain no recordings, coordinates or identifiers.

| Metric | Compared | Tolerance | Within tolerance | Median Skrita − Garmin | Median absolute difference | p95 absolute difference |
| --- | ---: | --- | ---: | ---: | ---: | ---: |
| Moving time, proposed thresholds | 1,928 | max(5 s, 5%) | 66.03% | −70.000 s | 137.419 s | 1,966 s |
| Moving time, final thresholds | 1,928 | max(5 s, 5%) | 86.46% | +2.006 s | 68.000 s | 926 s |
| Filtered gain | 1,921 | max(5 m, 10%) | 95.11% | −1.480 m | 6.320 m | 60.180 m |
| Filtered loss | 1,920 | max(5 m, 10%) | 96.25% | −2.423 m | 6.485 m | 74.300 m |
| Device ascent (unchanged) | 1,906 | max(1 m, 5%) | 100.00% | 0.000 m | 0.000 m | 0.900 m |
| Distance (unchanged) | 1,957 | max(1 m, 1%) | 98.26% | −0.001 m | 0.001 m | 15.383 m |
| Elapsed (unchanged) | 1,930 | 2 s | 97.15% | +0.001 s | 0.001 s | 1.061 s |
| Timer (unchanged) | 1,950 | 2 s | 97.33% | −0.030 s | 0.361 s | 1.259 s |
| Average HR (unchanged) | 1,926 | 1 bpm | 99.84% | −0.002 bpm | 0.250 bpm | 0.496 bpm |

The first proposal used 1.0 m/s for cycling and 0.5 m/s for skiing. A deterministic sample of 20 activities from each of six sports compared alternate thresholds, without modifying the live library. Cycling median absolute moving-time error fell from 175.0 s at 1.0 m/s to 41.9 s at 0.5. Alpine skiing fell from 714.5 s at 0.5 to 288.5 s at 0.3; cross-country skiing from 497.5 to 50.5 s. Foot/other thresholds stayed 0.5. The final full-copy rebuild uses 0.3 for alpine/cross-country skiing and 0.5 for other sports. These are versioned defaults. This exercise tunes agreement with Garmin, **not independently labelled movement truth**, and is not a held-out accuracy study.

Important limits: moving-time p95 discrepancy remains over 15 minutes. Pause reconstruction, long smart-recording gaps, very slow terrain and Garmin's own moving-time policy can differ. Elevation filtering does not establish sensor type, correct barometric drift or use a terrain model. GAP is an independent running-cost estimate with grade/coverage flags, not proprietary Strava or Garmin GAP. Walking/hiking use the requested running polynomial approximation. More smoothing is not automatically more accurate, so the 3 m elevation hysteresis was retained rather than fitted to every device total.

Verification: **135 Python tests**, Ruff lint/format (**48 files**), JS syntax and diff whitespace checks passed. **8 Swift tests with zero skips** passed against the live synthetic backend. **1 hosted Keychain test + 2 simulator UI tests** passed, covering activity headlines, split units, charts, demo navigation and connected relaunch. Physical-device build and installation succeeded; launch was blocked by the locked phone. The personal service was restarted with unchanged arguments and passed authenticated chart/list API checks. Its full reparse continues in the background; live aggregate validation is pending queue completion (latest PROGRESS checkpoint). One known Starlette test-client deprecation warning remains. Synthetic benchmark: 7,201 samples, first import 0.346 s, segment backfill 0.299 s, repeated import/matching 0.450 s, zero failed jobs.


## Live reprocessing and activity context — December 9, 2026

The previously queued reparse finished: **2,030 active activities at analysis 1.3.0, zero pending or failed jobs**. A read-only SQLite comparison with `worst=0` included **2,022** single-session provider-linked activities. No manual Garmin sync or second personal worker ran. Tolerances are unchanged from the table above; these are aggregate comparisons with Garmin, not independent ground truth.

| Metric | Compared | Within tolerance | Median difference | Median absolute difference | p95 absolute difference |
| --- | ---: | ---: | ---: | ---: | ---: |
| Distance (m) | 2,022 | 98.32% | -0.001 | 0.001 | 13.890 |
| Elapsed (s) | 1,995 | 97.24% | +0.001 | 0.001 | 1.006 |
| Timer (s) | 2,015 | 97.42% | -0.030 | 0.358 | 1.215 |
| Moving time (s) | 1,993 | 86.15% | +2.326 | 68.000 | 929.000 |
| Filtered gain (m) | 1,986 | 95.22% | -1.360 | 6.410 | 60.110 |
| Filtered loss (m) | 1,985 | 96.32% | -2.340 | 6.520 | 73.600 |
| Device ascent (m) | 1,971 | 100.00% | +0.000 | 0.000 | 0.910 |
| Average HR (bpm) | 1,991 | 99.85% | -0.004 | 0.252 | 0.494 |

The live moving-time p95 discrepancy remains 929 seconds; the earlier pause/terrain/skiing limitations still apply. Original recordings and source totals are unchanged. Ten recent activities queried through the new stored-results context read model averaged 0.027 seconds (maximum 0.042 seconds) on this library; this is a warm local spot check, not a scalability benchmark.

Activity context verification: **144 Python tests passed**, including ranking ties, sport separation, exclusions/tombstones, segment definition changes, metadata invalidation, bounds, authentication and concurrent read consistency. **9 Swift core tests passed with no skips**, including real synthetic HTTP decoding and route-summary provenance. **1 hosted Keychain test and 2 simulator UI tests passed**, including full-screen map open/close, split units, chart navigation and reconnect. Result bundle: `mobile/ios/DerivedData/Logs/Test/Test-Skrita-2026.12.09_07-17-05--0700.xcresult`. One initial Swift live-contract attempt failed because the synthetic server had not restarted after its restricted bind was denied; the rerun passed after an approved localhost restart. The known Starlette deprecation and nonfunctional Xcode debugger/AppIntents diagnostics remain.

Browser inspection on the fictional demo verified rendered statistics, km/mile switching, linked chart/track selection, power-chart toggling, route and ranked effort cards; no browser errors or warnings were returned. Chart tracks now use bounded points across the whole activity and preserve block/null-coordinate breaks. Backend/native integration caught and fixed missing route-analysis version/warnings; fixtures exercise non-null route data. Demo segment IDs/timestamps and related effort IDs are normalized consistently; regenerating both fixture files twice produced byte-identical output.

Deployment verification: restarted the existing personal service with an identical argument list; authenticated localhost context checks passed. Final signed physical-device build and installation succeeded, but launch was blocked by the locked phone, so no physical-screen/HTTPS runtime pass is claimed. Personal routing, originals and credentials were preserved. Ruff lint/format (50 files), Node syntax and whitespace checks passed.

## Activity search and PR counts — December 9, 2026

Synthetic query timing (Apple silicon, SQLite, one process, mean of five runs) on a generated library of **5,000 activities × 12 best efforts (60,000 rows)**, about 2.5 times the owner's current library: legacy `GET /api/activities` page of 200 with PR counts 55 ms (offset 4,800: 59 ms); `/api/activities/search` first page of 50 54 ms, next keyset page 71 ms; keyword search 29 ms; sport + date range 34 ms. No canonical stream is read. PR counts summed over all activities equalled the `/api/records` row count (48 = 48).

Query-shape choices measured on the same library: a `ROW_NUMBER()` window over the page's sports took 185 ms (612 ms when one sport dominated the targets); a per-effort "anything better in this sport?" probe took 3 ms on average but 514 ms when all cycling 1 km efforts were faster than every running effort, because the probe walks other sports' faster rows. The implemented one-pass `MIN` aggregate with `NOT INDEXED` plus an indexed tie probe stays about 50 ms in both cases and returned identical counts to the window ranking. Existing indexes are sufficient; no migration was added.

Tests: 15 new Python tests cover record-ordering equivalence (ties, power, sport separation, exclusions, tombstones, a seeded random library), legacy response shape and offset paging, keyset completeness with equal and unknown starts and an insertion between pages, ASCII case-insensitive keyword terms with literal `%`/`_`, sport and timezone-aware date bounds, and 422 validation.

## Power analysis — December 15, 2026

Power method 1.0.0 was run read-only over the 423 activities with power in the restored validation copy (114 cycling, 303 running and 4 indoor-running had a Garmin value to compare). Nothing was written to either library, and only aggregates are recorded. Garmin's values are another implementation, not ground truth.

| Comparison with Garmin | Cycling within 3% | Cycling median | Running within 3% | Running median |
| --- | ---: | ---: | ---: | ---: |
| Maximum power | 100.0% (114) | 0.00% | 99.7% (303) | 0.00% |
| Average power | 79.8% (114) | -0.67% | 100.0% (303) | +0.03% |
| Weighted power vs `normPower` | 86.6% (112) | -0.27% | 97.4% (303) | -0.09% |

Cycling power curve vs Garmin's `maxAvgPower_*`: 1, 5, 20 and 60 s 100% within 3%; 300 s 99.1%; 1,200 s 99.0%; 3,600 s 91.9%. All 2,082 stored 5 s–20 min power records equal the new curve.

Limits found: the 23 rides whose average differs by more than 3% have a median power coverage of 50%, and excluding zeros does not explain them; how Garmin fills those gaps is unknown. Garmin also reports long efforts across stops that Skrita rejects: 12 of 108 rides at 20 minutes and 33 of 95 at one hour have a Garmin value only. Calculation took 0.39 s per activity on average (maximum 4.2 s).

## Heart-rate load against Strava — December 15, 2026

The owner's existing Strava bulk export (through October 18, 2026) was matched to Skrita by start time, within two minutes: 1,845 activities have both a Skrita heart-rate load and a Strava Relative Effort.

- Correlation 0.97 (rank 0.98); 0.96–0.99 for running, cycling, hiking and both skiing types.
- Skrita's total is 1.72 times Strava's (yearly range 1.5–2.0). The default zone weights 1–5 are arbitrary units, so the difference is mainly scale.
- Smoothing both daily series with the same 42-/7-day averages gives correlations of 0.92 (fitness) and 0.93 (fatigue). This models Strava's scores from its exported efforts. It was not compared with the numbers on Strava's Fitness page.
- Against power-based load on 104 rides with a watch FTP, rank correlation is 0.88. The ratio varies from 1.2 to 3.0 by year, because it depends on the accuracy of the FTP.
- December 16: with the owner's go-ahead, the live zone weights were multiplied by 0.58 (1 / 1.72), putting loads on about the same scale. Correlations are unaffected.
- December 22: compared with Strava's own Training Trends chart for the last 31 days, read from a screenshot. Skrita's fitness was 0.83–0.86 of Strava's long-term load on every day, and fatigue averaged 0.88 of its short-term load. The scale factor is an average over the whole history, so a recent month can differ. The cause was not examined and the weights were not changed.
