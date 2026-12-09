# Foundation validation record

All fixtures and the demo are synthetic. No real Garmin account/device connection or personal activity accuracy claim is implied.

## Test coverage

The latest local suite has **83 passing tests** on macOS / Python 3.13.5 (December 6, 2026). The test files are organized by behavior:

- `test_parsers.py`: GPX sensors, untimed geometry, track boundaries, unsafe/invalid XML, naive timestamps, actual SDK-encoded multi-session FIT, corrupt FIT CRC, TCX laps and indoor data.
- `test_analysis.py`: time weighting, measured zeros, missing values, timer pauses, known-speed records, power integrals, gap exclusion, distance resets, unknown sports, and implausible running GPS jumps.
- `test_matching.py`: directed routes, separated parallel paths, interpolated segment gates, stops, shortcuts, two laps, reverse traversal, gaps, sparse review-only timing, incomplete start/finish coverage, and offset sample interpolation.
- `test_pipeline.py`: complete import/analysis/matching path, content deduplication, backfill/rebuild, corrupt-original retention, and tombstones.
- `test_operations.py`: backup/restore, manifest path validation, queue ownership/concurrency/recovery, bounded retries, running-job rerun races, stable inbox watching, definition versioning, changed-source conflicts, persistent review decisions, stale-match cleanup, and corruption diagnostics.
- `test_metadata.py`: reversible edits, conflict/no-op behavior, stale worker guards, successful decode history, safe session-layout rejection, review/tombstone persistence and backup of historical streams.
- `test_access.py` / `test_migrations.py`: private token files, authenticated API boundaries, refused unsafe network binding, existing-library migrations and baseline provenance.
- `test_training.py`: exact HRR zone boundaries, below-zone versus missing HR, coverage thresholds without extrapolation, timer-event union, unlocated pauses, date/timezone profile choice, invalid settings, exact daily recurrence/window initialization, incomplete/rest/warm-up behavior, settings revision conflicts, stale-result suppression, metadata/deletion/reparse and backup persistence.
- `test_providers.py`: failed page replay/checkpoint behavior and mocked Garmin token/cache/error classification. These are contract tests, not live Garmin validation.
- `test_api.py`: uploads, processing, metadata/stream/original/canonical export, segment history, records, delete/restore, timezone validation, empty sport-filter regression, trusted hosts, cross-origin writes, and bounded uploads.

Ruff lint, Ruff formatting, and JavaScript syntax checks accompany the test suite. One upstream Starlette warning deprecates its HTTPX test-client integration; it does not currently fail tests. A future dependency refresh can adopt the replacement after checking compatibility.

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

- Live Garmin auth/list/download/polling and normal device sync with the browser closed.
- Device-value comparisons on representative user files, including pauses, multisport transitions, and older FIT variants.
- Labeled real route/segment validation, separate tuning and holdout recordings, and measured false-positive/recall rates.
- History-size benchmarks, memory limits, worker restart during genuinely long calculations, and production migration/backup exercises.
- Full accessibility/responsive UI testing, actual authenticated HTTPS/physical-iPhone validation, and any hosting/deployment review. The token/TLS foundation has local coverage only.

Remote CI results were not inspected in this continuation; the checks reported here are local. Only the local Python version above was exercised; the declared 3.12/3.14 matrix remains to be executed.

## iPhone and training integration — December 6, 2026

- Native Foundation suite: **6 tests passed**, including the actual Swift-to-Python HTTP contract with `SKRITA_TEST_URL=http://127.0.0.1:8765`. Training DTO/fixture decoding and live series/segment data were exercised.
- Xcode simulator test action: **1 hosted Keychain test + 2 UI tests passed** on the dedicated iPhone 17 Pro / iOS 26.5 simulator. It verified credential create/read/rotate/delete, fictional demo navigation including the Training chart, live synthetic backend connection, and app relaunch.
- The earlier unsigned simulator run failed because Keychain access was unavailable. A screenshot confirmed the credential error. Simulator commands now use local ad-hoc signing (`CODE_SIGN_IDENTITY=-`); no Apple account is involved. First-launch bundled demo loading no longer depends on credentials.
- Current test result bundle is in ignored `mobile/ios/DerivedData/Logs/Test/Test-Skrita-2026.12.06_22-47-33--0700.xcresult`; build/test logs are `/tmp/skrita-ios-build.log` and `/tmp/skrita-ios-tests.log`. These temporary files may disappear; durable results are recorded here.
- The synthetic training demo's three loads are approximately 20, 22 and 19; the first day's fitness is 20/42, fatigue 20/7 and form 0. These are fabricated inputs, not personal physiology or a Garmin comparison.
- CLI backup/verification/restore passed with seven manifested files; doctor reported three originals/streams, no FK errors and no failed jobs. Training settings and the full daily series matched the restored library exactly.
- Ruff lint/format (40 Python files) and JavaScript syntax checks passed. One known upstream Starlette HTTPX deprecation warning remains. Xcode emits nonfunctional AppIntents metadata and simulator accessibility/measurement diagnostics; tests completed successfully.

Physical-device signing/networking, real HTTPS trust, Files-provider uploads, accessibility, background operation, real device HR/pause comparisons and sport-specific profiles are not validated by these simulator/synthetic checks.
