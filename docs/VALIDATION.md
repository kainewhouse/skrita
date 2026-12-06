# Foundation validation record

All fixtures and the demo are synthetic. No real Garmin account/device connection or personal activity accuracy claim is implied.

## Test coverage

The completed foundation suite has 49 passing tests on macOS / Python 3.13.5. The test files are organized by behavior:

- `test_parsers.py`: GPX sensors, untimed geometry, track boundaries, unsafe/invalid XML, naive timestamps, actual SDK-encoded multi-session FIT, corrupt FIT CRC, TCX laps and indoor data.
- `test_analysis.py`: time weighting, measured zeros, missing values, timer pauses, known-speed records, power integrals, gap exclusion, distance resets, unknown sports, and implausible running GPS jumps.
- `test_matching.py`: directed routes, separated parallel paths, interpolated segment gates, stops, shortcuts, two laps, reverse traversal, gaps, sparse review-only timing, incomplete start/finish coverage, and offset sample interpolation.
- `test_pipeline.py`: complete import/analysis/matching path, content deduplication, backfill/rebuild, corrupt-original retention, and tombstones.
- `test_operations.py`: backup/restore, manifest path validation, queue ownership/concurrency/recovery, bounded retries, running-job rerun races, stable inbox watching, definition versioning, changed-source conflicts, persistent review decisions, stale-match cleanup, and corruption diagnostics.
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
- Full accessibility/responsive UI testing, authentication for remote access, and any hosting/deployment review.

The supplied CI workflow has not been run remotely. Only the local Python version above was exercised; the declared 3.12/3.14 matrix remains to be executed.
