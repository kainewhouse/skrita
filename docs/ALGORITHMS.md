# Calculation and matching methods

The method strings and versions are part of stored results. All quantities use SI units. These methods are independently specified; numerical equality with Strava is not a target.

## Parsing and canonical data

Sample order is retained. UTC timestamps must include an offset; naive timestamps fail instead of assuming a timezone. Original device-local timezone is not yet extracted from FIT; reporting uses an explicit IANA timezone. Non-monotonic samples flag the activity, prevent automatic records, and remain in the archive for diagnosis.

GPX track segments are separate continuity parts. Separate GPX tracks/routes become separate activities. GPX routes with no time remain geometry only. TCX activities become canonical sessions; laps are preserved, additional tracks within a lap break continuity, while consecutive lap boundaries can connect if timestamps permit. FIT activity bounds are wall-clock bounds from recorded evidence (parser 1.1.0): the start is the session `start_time`, widened in single-session files to an earlier timed record or timer event (observed in alpine skiing); the end is the latest of the session's last timed record, last timer event, and `start_time + total_elapsed_time`. The session `timestamp` is when the summary was written: in real Garmin files it is minutes to hours after the last record, so it never sets the end unless nothing else bounds the session, and it only helps assign records in multi-session files. A session's record window is `[start_time, max(timestamp, start_time + total_elapsed_time)]`, clipped (end-exclusive) at the next session's start; an unclipped shared endpoint can bound both sessions without counting the adjacent interval twice. Timestamps more than seven days from the session start (observed: a corrupt summary written a century late) are ignored for bounds with `implausible_timestamp_ignored`. A device clock that skips 2¹⁶ − 1 seconds mid-recording (parser 1.2.0; observed in two Garmin files, where a six-hour outing appeared to last a day) is undone with `clock_jump_corrected`: only in single-session files, only when the last timer stop is 65,535 ± 2 s later than `start_time + total_elapsed_time`, and only when exactly one gap between records accounts for it. Later samples, laps and events move back by that amount; the original file is unchanged. Reparse treats each leg's start as its identity, so a refined end does not require explicit session mapping. Unknown/developer FIT fields remain recoverable from the original but are not all normalized.

The FIT SDK supplies scaled units and enum strings, and the adapter converts latitude/longitude semicircles to degrees. Enhanced altitude/speed take precedence when present; zero is retained. Timer starts/stops become intervals. CRC or decode errors fail the file; partial FIT recovery is not implemented.

## Timing, distance, and sensors

| Output | Current method |
| --- | --- |
| Elapsed | Canonical end minus start, including pauses (wall-clock span of the recorded activity; see FIT bounds above). Device totals retained separately: some devices' elapsed totals omit periods that are still recorded (observed: Garmin alpine skiing excludes lift time between automatic runs), and Skrita does not imitate that. |
| Timer | Union of FIT timer intervals when present, otherwise a valid device timer total; unknown stays null. |
| Derived distance | Monotonic recorded distance stream preferred; otherwise haversine GPS lengths. Valid continuous intervals count; with a monotonic recorded stream, a plausible-speed increase across a longer gap in the same continuity part also counts (`gap_bridged_m`), because the device odometer measured it. GPS chords across gaps never count. Device total retained separately. |
| Average speed | Derived distance divided by timer when known, otherwise elapsed. Method explicitly names the basis. Partial distance coverage is exposed. |
| HR, cadence, power averages | Duration-weighted left-hold sample values across valid intervals, clipped to known running-timer intervals. |
| Work | Integral of measured watts over those valid intervals, in joules; partial coverage is retained. |
| Ascent/descent | Filtered sample altitude (median/mean/hysteresis, below); device totals retained separately. No terrain correction service is implied. |

A valid interval has both timestamps, increasing time, matching continuity part, and duration at most 30 seconds. Longer gaps are never interpolated and always split best-effort and sensor windows; the only exception is that total distance keeps a recorded-odometer increase across a gap (analysis 1.2.0), since that distance was measured rather than inferred. The last sample has no assumed duration. Missing values are not zero; real zero power/cadence counts, while zero heart rate is treated as absent for averaging.

Distance resets fall back to GPS with a warning, and distance efforts become ineligible. Implausible interval speeds (including across bridged gaps) split distance continuity, are excluded from the total, and invalidate distance records. Device totals include such jumps, so activities with GPS glitches or vehicle travel recorded under a foot sport are lower than the device total by design. Current broad anomaly ceilings are 15 m/s running, 12 m/s walking/hiking, 45 m/s cycling (including assisted/indoor), and 100 m/s for other profiles. These are provisional quality gates, not sport performance models or calibrated device corrections.

Distance coverage is accepted interval seconds (including bridged recorded-distance gaps) / elapsed seconds, bounded to one. Sensor coverage uses valid exposure / timer or elapsed. If timer total exists but pause positions do not, samples cannot be placed precisely inside that timer; coverage is bounded and the method label indicates available inputs. This remains a validation point for TCX/FIT devices that omit timer events.

Geometry-only tracks do not produce timed distances or best efforts. Track geometry is still retained and can define a segment. Summary-only activities can use source distance totals. If only part of a timed track is valid, its derived distance is partial and clearly flagged, not silently replaced by a different number.

## Best efforts and records

Distance targets currently include 400 m, 1 km, one mile, 5 km, 10 km, half marathon, and marathon. Search each continuous distance/time block separately. Piecewise-linear distance interpolation yields candidate windows at both start knots and shifted finish knots. Stops inside a window count in elapsed time; a start at a stationary distance uses departure and a finish uses arrival. Tie order is deterministic.

Power durations are 5, 30, 60, 300, and 1,200 seconds. Piecewise-constant power is integrated into cumulative work. Candidate starts include sample boundaries and boundaries shifted backward by the target duration, which catches optima between sample timestamps. Missing power, a gap, or an explicitly paused timer breaks the window. A measured zero does not break it.

Only complete valid windows yield efforts. An activity may have a valid effort outside an unrelated gap, while a window spanning that gap is rejected. Sport categories are separate, including recognized indoor/assisted categories. Unclassified (`other` or numeric GPX type) sports produce review-only efforts. Reversible sport overrides are available through the API/CLI; they preserve decoded source values and trigger reanalysis with the effective category.

Personal records use the minimum eligible distance time or maximum eligible power for each sport/kind/target. Ties use earliest effort timestamp then stable ID. Exclusions and activity tombstones are applied at query time. Annual rankings are not yet exposed, but timestamps and individual effort rows support them.

### Current-library PR count (activity lists)

Designed and documented on 2026-12-09 before implementation (roadmap item 8). Every activity summary returned by `GET /api/activities` and `GET /api/activities/search` carries an integer `pr_count`, defined as:

> the number of this activity's stored `best_efforts` rows that are eligible (`eligible=1`), not excluded (`excluded=0`), and **currently rank 1** among all eligible, non-excluded efforts from non-deleted activities with the same effective sport, kind and target, using exactly the personal-records ordering above (ascending elapsed time for distance targets, descending watts for power durations, then earlier effort start, then effort ID).

This is the same ranking as `/api/records` and the `rank` in `/api/activities/{id}/context`: an activity's `pr_count` equals the number of `/api/records` rows whose `activity_id` is that activity. Properties and limits:

- It is a **current-library** count, not the number of achievements the activity earned on the day it was recorded. Importing an older, faster activity, deleting or excluding a faster effort, or changing a sport override can raise or lower the count of earlier activities. A historical-achievement timeline would need stored per-date rankings and is not implemented.
- Ties never produce two PRs for one target: the earlier effort (then lower ID) wins, as in `/api/records`.
- Activities whose analysis is pending, ineligible for records (for example unclassified `other` sports), or without timed GPS/power have `pr_count` 0. Clients should not imply "no PRs" for an activity whose `analysis` is still null.
- Segment efforts are not included; only distance and power best efforts count.
- No new calculation, version or persisted cache is introduced. The count is derived at query time inside the list query from stored rows, so exclusions and tombstones apply immediately. No canonical stream is read.

## Whole routes

Route grouping requires continuous timed GPS, no parser warnings, at least three points, and at least 100 m. Candidate routes share sport, similar distance, and start/finish proximity. Length must agree within 8%; endpoints within 35 m. Uniformly resampled paths use monotonic discrete Fréchet reachability at 35 m tolerance to preserve order and direction.

Routes are not invariant to changing the starting point of a loop. Reverse routes are separate. There is no elevation or map-network inference. Nearby parallel paths inside GPS tolerance may be indistinguishable. Uniform resampling is capped at 400 points; long or complicated tracks need denser/spatially adaptive validation before claiming accurate grouping.

## Personal segments

Definitions use inclusive indices along an activity and retain full geometry, direction, sport, source activity, length, and definition version. Minimum length is 50 m. Reference geometry must contain coordinates in a single continuity part. Definition creation from timed data must not bridge unusable gaps; untimed geometry is valid for defining a path.

1. Use the R-tree bounds as a broad candidate shortlist.
2. Establish perpendicular gates from the reference start/end tangent directions. A recorded edge must cross each gate forward; simply beginning a few metres inside the segment is insufficient.
3. Require a crossing within 15 m of each endpoint. Interpolate crossing time along the recorded edge.
4. Try finishes chronologically. Require continuous, plausible GPS and path length within max(20 m, 10%) of reference.
5. Validate full ordered path alignment at 25 m tolerance, using samples spaced about 10 m apart, capped at 500 points.
6. Accept the first valid finish, then consume that traversal. This supports multiple laps and does not choose the fastest possible pairing.

Elapsed time includes stops. Boundary timing uncertainty is conservatively reported as the sum of both bracketing intervals; it does not quantify positional GPS error. Boundary intervals over ten seconds produce review-only efforts. Unclassified sports also remain review-only. Metadata identifies algorithm version, tolerance, source sample indices, boundary separation, and synthetic-only validation status.

The matcher rejects synthetic reverse traversals, shortcuts, long gaps, incomplete boundary coverage, and well-separated parallel routes. This is **not** proof of the specification's real-data no-false-PR/95%-recall gate. Switchbacks, interwoven paths, near-parallel trails, noisy stationary starts, antimeridian/polar geometry, and very long segments need labeled recordings and stronger diagnostics. Current numerical tolerances are provisional.

## Training load and fitness (proposed)

**Status: implemented with synthetic validation; real-device comparison remains open.** On December 6, 2026 the user confirmed configurable five-zone heart-rate-reserve defaults, weights 1–5, and 42-/7-day averages. No personal heart-rate values are assumed. These are independent training-trend methods; do not label the score Strava "Relative Effort" or claim numeric parity.

**Heart-rate settings.** Store dated history of maximum and resting heart rate, plus optional lactate-threshold heart rate. An activity uses the latest profile effective on or before its start date in the configured reporting timezone. The whole activity load is assigned to that start date, including overnight activities. Profiles are library-wide in this first version; sport-specific profiles are deferred. Profiles before the first supplied effective date remain unknown. Reporting timezone and method parameters are explicit versioned inputs. Changing settings recalculates load for affected dates, like any other input revision. Confirmed default: five zones by heart-rate reserve (50–60, 60–70, 70–80, 80–90, 90–100%). Threshold-based zones are the alternative.

**Time in zones.** Integrate valid heart-rate exposure (the same valid, timer-clipped intervals used for the heart-rate average) into non-overlapping zones. Time below zone 1 is recorded but carries no load. Coverage includes all valid positive heart-rate exposure, including below-zone time, divided by timer time (elapsed when no timer information exists). Exact lower bounds belong to the higher zone; values above the configured maximum stay in zone 5 and are flagged. Invalid/non-monotonic time suppresses load. If device timer totals indicate pauses but no timer-event locations exist, load remains unknown (`unlocated_timer_pauses`) instead of assigning those intervals arbitrarily.

**Per-activity heart-rate load** (`hr_zone_load`, version 1.0.0). Sum of minutes in each zone multiplied by a zone weight. Confirmed configurable default: 1, 2, 3, 4, 5 for zones 1–5. (The owner's own library uses these times 0.58 since December 16, 2026, to match the scale of Strava's Relative Effort; see [VALIDATION.md](VALIDATION.md#heart-rate-load-against-strava--december-15-2026).) Activities with heart-rate coverage below 50% produce no load and an `insufficient_hr_coverage` warning; they are never treated as zero.

**Optional power load** (rides with power). Implemented per activity as [power analysis](#power-analysis-power-method-100), never mixed into the heart-rate series. A power-based fitness/fatigue trend is not implemented.

**Daily series.** One value per local calendar day in the reporting timezone: the sum of that day's activity loads. A day with no activities is a known rest day only after the first imported activity. A day containing an activity without usable load is marked `incomplete`, not zero.

**Fitness, fatigue, form.** Exponentially weighted averages of the daily series:

- `fitness_t = fitness_(t-1) + (load_t − fitness_(t-1)) / 42`
- `fatigue_t = fatigue_(t-1) + (load_t − fatigue_(t-1)) / 7`
- `form_t = fitness_(t-1) − fatigue_(t-1)` (yesterday's values, so today's workout does not change today's form)

Confirmed configurable smoothing periods are 42 and 7 days; no Strava constants are claimed. Both series start at zero on the first imported day, and the first 42 days are flagged `warm_up`. Incomplete days carry the previous values forward with a flag rather than counting as rest. A persistent `history_incomplete` flag records that missing input still affects later estimates. Days before the first imported activity have null trends; zeros initialize the first imported day only. Requested date windows use earlier imported history for initialization, not a new zero at the window boundary. Rest-day inference assumes the imported history is complete; it is not evidence of Garmin backfill completeness.

These values describe training trends. They do not establish medical readiness.

## Moving time, elevation, splits, GAP and chart streams (planned)

**Status: implemented (roadmap item 6), analysis 1.3.0.** Design finalized on 2026-12-08 before implementation. Thresholds were compared with Garmin `movingDuration` / `elevationGain` on a restored copy of the real library (aggregate results in VALIDATION.md); they remain estimates without labelled movement/altitude ground truth. ANALYSIS_VERSION is 1.3.0 for these methods. Existing metric names stay unchanged.

- **Moving time** (`moving_time_s`, `average_moving_speed_mps`, `average_moving_pace_s_per_km`). Uses the same valid intervals as distance (at most `MAX_GAP_S`, same continuity part, below the sport speed ceiling), clipped to timer intervals. An interval is moving when its speed is at or above a sport-specific stop threshold. Speed is measured over a centred 10 s window: the difference in recorded distance, or the straight-line GPS displacement when there is no recorded distance, so GPS jitter while standing still is not counted as movement. Validated-copy defaults: 0.5 m/s for foot sports, cycling and other sports; 0.3 m/s for cross_country_skiing and alpine_skiing. The original proposal was 1.0 for cycling / 0.5 for skiing; a stratified comparison favored lower thresholds for slow cycling and ski ascents (see VALIDATION.md). These remain estimates, not labelled ground truth. A run of slow intervals counts as a stop only if it lasts at least 5 s. A bridged recorded-distance gap counts as moving (timer-clipped) when its average speed is above the threshold. Without motion data, moving time falls back to timer time, and the method label says so. Average moving speed = `distance_m / moving_time_s`.
- **Elevation** (`elevation_gain_m`, `elevation_loss_m`). The device totals stay as `device_ascent_m` / `device_descent_m`. Smoothing: a 5-sample median filter to remove spikes, then a centred moving average, then a dead-band (hysteresis) accumulator. The 3 m dead-band is explicit; canonical data does not establish barometric versus GPS origin. Aggregate comparison supported retaining this default. Altitude change across a gap counts only if the timer ran through the gap. The smoothed profile feeds the charts and the grades.
- **GAP** (`average_gap_pace_s_per_km`). Uses the Minetti et al. (2002) energy-cost-of-running polynomial: C(i) = 155.4i^5 − 30.4i^4 − 43.3i^3 + 46.3i^2 + 19.5i + 3.6 J/kg/m, with the grade i taken from smoothed elevation over a centred distance window. Equivalent flat speed = speed × C(i)/C(0). This is not Strava's proprietary GAP. Foot sports only: running, trail_running, walking, hiking.
- **Splits** (per km and per mile, plus a final partial split). Each split has elapsed and moving time, moving pace, GAP, smoothed elevation change, and duration-weighted heart rate and cadence. Splits are cut along the distance blocks. Paused or gap time is not added to elapsed time inside a split.
- **Chart streams**. A new endpoint returning aligned series downsampled to at most 2,000 points (by time and by distance): smoothed elevation, pace, GAP, heart rate, cadence, power, latitude and longitude. The existing `/stream` endpoint stays unchanged.

### Version 1.3.0 implementation decisions

The planned field names above are retained. The heading keeps its old anchor for existing links. All new metrics carry method, coverage and parameter details. No storage migration is needed: splits live in versioned analysis JSON, omitted from activity list responses. Source streams and device totals remain unchanged.

- **Continuity and moving time:** share distance interval selection with the existing distance calculation. Estimate speed at each interval midpoint from linearly interpolated positions/odometer within ±5 seconds, clipped to its continuous, timer-active block. GPS uses endpoint displacement, not the sum of jitter. Slow runs shorter than 5 seconds count as moving; longer runs are entirely stopped (no retrospective 5-second deduction). Explicit pauses and invalid/missing intervals break runs. Recorded-distance gaps over 30 seconds use their own mean speed, never a short-stop exception; their clipped moving duration is reported separately. Partial timer intervals receive proportionate distance. No motion evidence uses a valid timer total as a labelled fallback, never elapsed time. Invalid or unordered timestamps suppress the new timed metrics and splits. Coverage is observed active motion seconds / timer (elapsed if unknown); unknown pause locations are flagged. Moving pace uses the existing total distance, so its provenance also exposes distance coverage and paused/gap distance limitations.
- **Elevation filter:** median of at most five consecutive samples, then centred five-sample arithmetic mean, truncated at block ends. Missing altitude, continuity breaks and pauses split smoothing. A 3 m reversal hysteresis follows extrema, booking an excursion only once it reaches 3 m; sub-threshold terminal changes are discarded. Sensor type is not preserved in the canonical schema, so do **not** guess barometric/GPS origin from file type. The same explicit 3 m default applies to unknown sources. Across a long gap, only explicit timer events proving the entire gap active permit the endpoint elevation change to count; it is flagged. No elevation correction service or terrain model is implied. Elevation coverage measures observed active interval duration, not distance. Stationary altitude drift remains a limitation.
- **GAP:** centred 100 m distance window within continuous active distance/elevation blocks; shorten at endpoints, require at least 10 m support. Clamp grade to ±0.45 (flagged) rather than extrapolating the polynomial beyond the study. Integrate equivalent-flat distance `distance × C(grade)/3.6`; average GAP is moving seconds with known grade divided by equivalent-flat distance, times 1,000. Coverage is grade-known moving seconds / all moving seconds; missing elevation never becomes flat. The running polynomial is used for the requested running/trail_running/walking/hiking categories, explicitly an approximation for walking/hiking, not the paper's separate walking model. Indoor running is omitted without terrain. [Minetti et al. (2002)](https://pubmed.ncbi.nlm.nih.gov/12183501/) tested treadmill slopes from −0.45 to +0.45; this independent estimate is not Strava GAP and does not model trail surface, wind or technical terrain.
- **Splits:** `splits.km` / `splits.mile`, with ordinal, block index, start/end distance, distance, elapsed and moving seconds, moving/GAP pace, elevation change, time-weighted HR/cadence and coverage. Reset split boundaries per continuous timer-active distance block, retaining a final partial in each block. Never connect parts or include long bridged gaps. Elapsed here means the sum of accepted, timer-active interval seconds, not wall-clock span. Interpolate exact distance boundaries; sensor exposure uses duration and measured zero cadence, excluding zero HR. Elevation change is null unless all split intervals have elevation. GAP remains partial with explicit coverage. Start/end distances use the activity's accepted distance axis (so gaps/paused travel can leave holes). Km/mile split lengths are 1,000 / 1,609.344 m.
- **Charts:** `GET /api/activities/{id}/charts?axis=distance|time&max_points=2000` (2–2,000). Return aligned actual sample rows, shared block IDs, sample indices, elapsed seconds, cumulative accepted distance, smoothed altitude, moving pace, Minetti GAP, sensors and coordinates; missing values remain null. Select nearest rows at evenly spaced axis targets, retaining first/last and original order, with index fallback for absent/non-monotonic axes. No interpolation across gaps; clients group lines by block and break at missing values. This is display thinning, not an extrema-preserving scientific resample; stats always use full resolution. Return calculation version and stream/metadata provenance. Compute on demand from canonical input/effective sport; do not persist the large chart arrays. The existing raw `/stream` endpoint stays unchanged.

## Power analysis (power method 1.0.0)

Roadmap item 13. Independent, documented methods; the trademarked names used by other products are not claimed. `src/skrita/power.py` is pure; `power_store.py` persists and queries.

**What is stored.** One FTP-independent measurement per recording (`activity_power`): the power curve, average/maximum/weighted power, work, exposure per recorded wattage, coverage and warnings. It is valid while the canonical stream hash and method version are unchanged, so renames, sport edits, segment changes and FTP edits need no recalculation. Intensity, load and zones are derived at read time from the measurement, the effective sport and the FTP in force on the activity's start day (reporting timezone from training settings).

- **Continuity.** Power is held from each sample to the next, for at most 30 s. Missing power, a recording gap, a track break or any timer pause ends a block. A measured zero is data; missing power is never zero. This is the same rule as the 5 s–20 min power records, and both share one implementation (`power_blocks`).
- **Power curve.** Highest mean power for 31 durations from 1 s to 6 h, wholly inside one block. Candidate windows start or end on every sample, which is exact for piecewise-constant power. Values are rounded to 0.001 W so equal efforts tie; the earliest wins. A window never crosses a pause, so long durations are missing from rides with stops (see [VALIDATION.md](VALIDATION.md#power-analysis--december-15-2026)).
- **Weighted power.** Trailing 30 s mean evaluated every second, raised to the fourth power, averaged, fourth root. Only complete 30 s windows inside a block count. Activities with under 20 minutes of power carry `short_weighted_power`.
- **FTP.** Dated values entered by the user, separately for cycling (including indoor and e-bike) and running (including indoor). One group's value is never applied to the other: running power is a device estimate of a different quantity. No value applies before its effective date.
- **Intensity** = weighted power / FTP. **Power load** = hours of valid power × intensity² × 100, so one steady hour at FTP is 100. Load is withheld below 50% coverage (configurable) or when pauses cannot be located, and partial coverage is never scaled up. It is a separate number and does **not** feed the heart-rate fitness/fatigue series.
- **Zones.** Seven, with configurable lower bounds at 0, 55, 75, 90, 105, 120 and 150% of FTP. A wattage exactly on a bound belongs to the higher zone. Coasting is in zone 1.
- **Library curve.** Best value per duration for one effective sport and an optional local date range. An activity with any excluded power record, or a reading above 2,500 W (`implausible_power`), is left out entirely, because a spike contaminates neighbouring durations. The count left out is reported.
- **FTP estimates.** For each month, 95% of the best uninterrupted 20 minutes. These are shown beside configured values and never applied. A month without a hard effort reads low.

### Profiles from Garmin

`skrita physiology` previews, and with `--apply` saves, dated profiles taken from the owner's own Garmin data. These are Garmin's results with Garmin's dates, not Skrita estimates.

- **FTP.** Each FIT recording stores the FTP the watch was using (`zones_target.functional_threshold_power`, or `session.threshold_power` in older files). A profile starts on the local day the value first differs, separately for cycling and running. Values outside 50–700 W are ignored. The watch updates its cycling value only from suitable rides with power, so it can be out of date.
- **Resting heart rate.** Garmin's daily value varies by several beats. Each month uses the median of the 28 days before it starts, and needs at least seven values; otherwise the previous profile continues. Only earlier days are used, so a past month never changes.
- **Maximum heart rate.** Entered by the owner. Garmin's automatic maximum follows sensor spikes and is not used.
- **Automatic updates** (`--auto`) add later changes after each sync and never replace an existing or manually entered profile.

## Pace zones and race predictions

Pace method 1.0.0, roadmap item 15. `src/skrita/pace.py` is pure; `pace_store.py` persists and queries. Running and indoor running only.

**What is stored.** One threshold-independent measurement per run (`activity_pace`): moving seconds per flat-equivalent speed, the fastest flat-equivalent effort at each best-effort distance, coverage and warnings. Zones, the threshold estimate and predictions are derived when read, so changing a threshold recalculates nothing.

- **Flat-equivalent speed** is speed × Minetti cost ratio, on the same smoothed grades as [GAP](#moving-time-elevation-splits-gap-and-chart-streams-planned). Indoor runs, and outdoor runs without altitude, use plain pace; the latter carry `no_elevation_data`.
- **Steep limit.** The Minetti ratio describes running. On steep ground people hike, and full credit turned a hike up a 25% grade into a fast mile. Efforts therefore get no credit beyond a cost ratio of 1.5 (about an 8% grade), and moving time above it is reported as steep climbing, outside the zones. The limit is a judgement: 1.3 moved the estimated threshold by about 4% on the owner's library.
- **Efforts** count standing still as elapsed time. A timer pause, recording gap or stretch without a usable grade ends an effort.
- **Threshold pace** is the pace that could be held for one hour. The owner can enter dated values. Without one for that day, Skrita estimates it: each effort from the 90 days before the run is converted to one hour with Riegel's formula, and the fastest result wins. The run itself does not count. An estimate can be turned off (`use_estimate`) and always says which run it came from.
- **Zones.** Six, with configurable lower bounds at 0, 78, 88, 95, 101 and 111% of threshold *speed*. A speed exactly on a bound belongs to the faster zone. The bounds are a convention, not a measurement.
- **Race predictions** (5 km, 10 km, half, marathon) use Riegel's formula, `T2 = T1 × (D2 / D1)^1.06`, on every effort from the last 90 days and keep the fastest time. Sources must last 3.5–230 minutes, the range Riegel fitted, and the target must be within 4.5 times the source distance; otherwise there is no prediction.
- **Left out entirely:** runs with an excluded distance record, and runs with an effort faster than the world record (`implausible_pace`). The count is shown.

**Read predictions as "recent runs support at least this".** They assume a flat road and an all-out source. Training runs are rarely all-out, which makes predictions slow; marathon predictions also assume endurance training that this method does not check, which can make them fast. Nothing is calibrated against the owner's race results.

Not done: pace zones for other sports, cooling or altitude corrections, and a pace-based load.

## Not implemented

Sport-specific HR profiles and population comparisons. Library-wide dated HRR zones, zone load and fitness/fatigue/form are implemented as described above. Canonical samples, laps, timer intervals, result provenance, and versioned jobs provide extension points for these features.


## Derived device-lap statistics (lap method 1.0.0)

`lap_stats.py` returns derived values alongside each unchanged canonical device lap. Explicit source start and end are required: missing, reversed or zero-width bounds keep the source lap and return null derived values. Shared endpoints have zero exposure; positive overlaps are flagged and are not silently reassigned, so overlapping laps must not be summed. Out-of-activity bounds are also flagged.

Full-activity accepted distance edges, timer union, filtered altitude, centred motion decisions and Minetti grades are prepared once using analysis 1.3.0 helpers. Lap windows fractionally clip these intervals rather than rerunning smoothing or stop detection at every boundary. Derived lap distance includes only timer-active accepted distance; this differs from the whole-activity headline's distance basis when travel occurs during pauses. Long measured-odometer bridges may contribute distance/movement with an explicit warning, but never sensor exposure or GAP. Moving pace uses recorded moving duration / accepted timer-active lap distance; GAP uses the same moving grade-supported equivalent-flat-distance method and is null for non-foot sports.

HR/cadence/power means integrate left-held valid sensor intervals independently of GPS. Zero HR is absent; measured zero cadence/power is valid. No exposure yields null, never invented zero. Coverage uses exact event-active time when known, otherwise the explicit lap wall-clock span. A source lap timer total is preserved and labelled but cannot locate pauses; unknown pause locations are warned, observed means are not extrapolated. Known fully paused windows may produce zero derived movement/distance.

This is an on-demand calculation with its own version and the underlying analysis version; no stored personal records or original lap totals are replaced, and no library rebuild/migration is required. Typical consecutive laps visit intersecting prepared intervals using binary search; entirely overlapping source windows can still require samples × laps work. Full canonical streams remain subject to the existing memory caps.


## Home cards and progress (home method 1.0.0)

**Status: specified December 9, 2026 before implementation (roadmap item 9).** `GET /api/home` and `GET /api/progress` (capability `home_cards`) aggregate stored results only: activity rows, the stored analysis metrics, stored per-activity `hr_zone_load` results and stored best efforts. They never read canonical streams. These are Skrita's own definitions; no Strava number is reproduced or claimed.

**Inputs per activity.** Effective sport (`activities.sport`, which includes overrides), start instant, and four stored analysis values: `distance_m`, filtered `elevation_gain_m`, `moving_time_s` and `elapsed_s`. An activity whose analysis is pending, or an older analysis lacking a metric, contributes to the activity count but not to that metric's sum; each sum reports how many counted activities lacked the value (`missing`). Missing values are never treated as zero. Deleted activities are excluded. Activities without a start time are excluded and counted (`undated_count`).

**Local days and weeks.** The request names an IANA timezone (`tz`; default: the training reporting timezone). An activity belongs to the local calendar date of its start instant in that timezone; the whole activity counts on that date, including overnight activities (the same rule as `/api/summary` and training load). Weeks start on **Monday** and run Monday–Sunday in local dates (ISO weeks); DST changes do not matter because only local dates are compared. `as_of` (default: today in `tz`) is the reference date: activities dated after it are ignored by every date-based card, so a fixed `as_of` reproduces a historical view. The week start is fixed to Monday in this version.

**This week.** Totals for the week containing `as_of` (distance, elevation gain, moving time, count), plus the same totals for that week and the 11 preceding weeks (12 weekly values, oldest first) for the card chart.

**Progress ranges.** Each range is an inclusive window of local dates ending on `as_of`:

| Range | Window start | Buckets |
| --- | --- | --- |
| 7D | `as_of − 6 days` | daily |
| 28D | `as_of − 27 days` | daily |
| 3Y | three calendar years before, plus one day | calendar months |
| ALL | earliest dated matching activity through the chosen end | months, or twelve-month periods beyond eight years. Prior totals are placeholders and there is no comparison. |
| 1M | one calendar month before `as_of`, plus one day (day clamped to month length) | daily |
| 3M / 6M | three / six calendar months before, plus one day | Monday weeks |
| YTD | 1 January of `as_of`'s year | Monday weeks |
| 1Y | one calendar year before, plus one day | Monday weeks |

Weekly buckets are clipped to the window, so the first and last bucket may be partial; each bucket reports its own start and end date. The **prior equal range** is the same number of days immediately before the window, except YTD, whose prior range is 1 January to the same month and day of the previous year (29 February maps to 28 February). **% change** = 100 × (current − prior) / prior for each metric; it is null when the prior total is zero (no meaningful percentage), and both totals carry their `missing` counts. Count has no missing values.

**Streak (weeks).** A week is active when it contains at least one dated activity on or before `as_of` (matching the sport filter); analysis completeness does not matter. The **current streak** is the number of consecutive active weeks ending at the current week if it is active, otherwise ending at the previous week — the in-progress week cannot break a streak until it ends (`current_includes_this_week` says which). If neither the current nor previous week is active the current streak is 0. The **longest streak** is the longest run of consecutive active weeks in all history up to `as_of`; ties choose the most recent run. The drill-down lists the 10 most recent runs.

**Training log mini.** The current and previous week, Monday–Sunday, with each day's activities (start order) carrying sport and a duration: `moving_time_s` when known, else `elapsed_s` (`duration_basis`). Clients colour dots by sport and size them by duration. At most 40 activities per week are listed; a `truncated` count reports the rest.

**Fitness.** The existing training method (42-/7-day recurrences, missing-data and warm-up flags) applied to the stored per-activity loads, filtered by sport when requested, exactly as `/api/training/series`. Training days use the **training reporting timezone**, not `tz`. The card window is `as_of − 89 days … as_of`; current fitness is the value on `as_of`; the 30-day change is fitness on `as_of` minus fitness 30 days earlier, null when either is null.

**Weekly load and usual range.** Labelled *Skrita HRR zone load*, never Strava Relative Effort. Each activity is **scored** (current stored result with a load), **unscored** (current result whose load is null: missing profile, insufficient heart-rate coverage, unlocated pauses or invalid timing) or **pending** (no current result for the active settings/method/input). A week's total is the sum of scored loads in `tz` weeks; counts of unscored and pending activities are reported, and unscored activities add nothing (the total describes scored training only). The **usual range** comes from the 12 complete weeks immediately before the current week, restricted to weeks on or after the week of the first dated activity matching the filter, and excluding any week with a pending activity; weeks with no activities count as zero. With at least 4 such weeks and at least one scored activity among them, the band is the 25th–75th percentile of those weekly totals using linear interpolation between order statistics (`(n − 1)·p` position); otherwise the band is null with a reason (`insufficient_history`, `no_scored_activities`). Status compares the week-to-date total: `below` (< low), `within`, `above` (> high) or `unknown`; early in a week a low reading is expected. The card also returns the day-by-day cumulative total for this week (null after `as_of`) and last week, last week's total, the 12 weekly totals for the drill-down chart, and this week's activities with their loads (at most 40).

**Training zones.** Time in each of the five HRR zones plus below-zone time over the last 30 local days (`as_of − 29 … as_of`) and the 30 days before, summed from current stored results that had a heart-rate profile (including partial coverage; observed exposure is not scaled). Other activities are counted as `excluded`. The top zone is the zone with most time (null when there is none); its change is current minus prior seconds.

**Best efforts.** The most recent five rank-1 efforts per sport/kind/target in the **current library** — the same ranking as `/api/records` (eligible, not excluded, non-deleted; ties earliest start then ID) — sorted by effort start, newest first. These are current-library ranks, not a timeline of records as they stood when set; `as_of` does not filter them.

**Monthly.** The calendar month containing `as_of` (day 1 through `as_of`) and the whole previous calendar month, in `tz`. For each metric, a daily cumulative series: the value on day *d* is the sum of the metric over local dates 1…*d* of that month. The headline compares this month to date with the previous month to the same day of month (clamped to its length) and also gives the previous month's full total.

**Sport filter.** `sport` restricts every card, including fitness, load, zones and best efforts, to the effective sport category. `sports` lists the categories present (with counts) for the filter chips, independent of the filter.

**Cost.** One SQL statement extracts the four metric values (SQLite JSON functions) and training state for all non-deleted activities; best efforts use the existing ranking query. Everything else is a single pass in Python plus the daily fitness recurrence from the first activity. Responses are bounded (12 weeks, ≤ 2 × 40 log entries, 90 fitness days, 5 efforts, ≤ 62 monthly days, daily, weekly or longer progress buckets).

## Training log and calendar (method 1.0.0)

The log and calendar use stored activity summaries and analyses in one SQLite read snapshot; they never parse tracks or calculate new effort records. Whole activities belong to their start date in the requested IANA timezone (default: training reporting timezone). Undated activities are excluded from calendar cells and counted explicitly. Deleted activities are excluded. Sport filters use effective activity metadata.

Weeks run Monday–Sunday. A month log includes complete overlapping weeks, with `in_month` on each day; its headline totals cover only the selected month, while weekly totals include the displayed adjacent-month days. Per-day activity lists are bounded (default 40, maximum 100); `truncated` reports omitted rows, but totals include them all. The annual calendar returns every day of all 12 months, including leap days and empty days.

Duration uses stored moving time when available, otherwise elapsed time, with `duration_basis` on each activity. Distance, duration and moving-time totals sum known values and report missing-value counts; an empty day's zero is distinct from activities with unknown measurements. PR counts mean best efforts currently ranked first in the eligible library, matching the Activities list; they are not achievements as of the recording date. This view introduces no parser, analysis, matching or training-load version change. Tag filtering is unavailable until a tag model exists.

## Activity chart speed

Chart points expose `speed_mps` for display. A recorded sample speed takes priority, including zero. Where it is absent, the chart uses distance divided by elapsed time for a valid whole active interval beginning at that sample. The fallback excludes invalid distance edges, gaps and partially paused intervals. Explicit timer pauses suppress speed points while paused. When pause locations are unavailable, the chart cannot identify them. The final sample has no interval fallback. These values are a presentation stream and do not change stored analysis, records or the analysis version.

## Route discovery 1.1.0

The local scan reads every active recording. The existing whole-route matcher supplies repeated routes. For shorter stretches, the scan works per sport and gives each activity one vote per candidate even when the activity repeats a lap. There is no third-party route lookup.

* Keep continuous timed parts of at least 300 m. Break at missing positions, part changes, invalid intervals, or jumps above the sport speed ceiling. Skip recordings flagged for non-monotonic timestamps. Retain real sample indices at roughly 18 m spacing.
* Every fourth retained point can seed a section around 500, 1,100 or 2,300 m. Require at least 30 seconds, a margin beyond both ends and relatively straight, moving approaches. Group by ordered start, middle and finish cells on two offset grids. These coarse votes can usefully combine trips with different overall starts and finishes.
* With three or more voters, choose the observed reference closest to the median endpoint coordinates. Weight distinct outings by length to the power 0.38 and give climbs, descents and near-circuits a 1.4 multiplier. A climb or descent needs at least 20 m net change and 3% grade. An end within 60 m of the start is a possible circuit, including some out-and-backs. Avoid uphill alpine ski and snowboard suggestions because of lifts. Suppress overlapping proposals and shortlist at most 16 per sport and 8 per kind.
* Reopen the original canonical samples. Run the directed segment matcher against each voter's entire full-resolution recording. Require eligible traversals lasting at least 30 seconds on at least three distinct activities, including the reference. The displayed count is a lower-bound search within the shortlist, subject to the matcher's positional errors. It is neither a PR nor a complete backfill. The saved segment gets its own full comparison. No original or derived performance records are changed by a scan.
* Net elevation and grade use one reference recording's endpoint heights, which can be noisy. Years and month counts use stored UTC starts. Fixed windows can cut a longer climb short. The approach can miss matches at grid edges, on irregular GPS tracks, or among excluded candidates. It cannot identify road intersections, distinguish every parallel path or prove a segment is safe to ride. No real-track recall or precision claim is made.


## Personal segment results and profiles 1.0.0

Discovery 1.1 retains every qualifying crossing in each shortlisted outing. One outing still contributes at most one vote. The independent 1.0 sketches remain reusable. The versioned report is private and disposable. Review counts and fastest times only describe the scan. A saved definition compares all same-sport activities, including later imports. The activity page suppresses duplicate suggestions with the exact same start and end as a saved match.

Eligible saved efforts use their current definition and the same elapsed-time, start and ID tie-break order as activity context. Excluded efforts and non-eligible crossings remain visible without ranks. Removing or reclassifying a source invalidates its suggestions. Renaming changes the current label without altering a time. No scan writes to saved segment or personal record tables. Independent real-track accuracy review remains open.

The on-demand profile reads a single immutable stream pinned to the selected crossing. Both boundaries interpolate positions on the shortest longitude arc and altitude where supported. The x-axis accumulates clipped GPS edge distance. Net change and mean grade use endpoint heights and horizontal distance. Elapsed time includes stops. Sensor means weight valid left-held observations by timer-active seconds. Zero power and cadence are observations. Zero heart rate is missing. Without timer events pause locations are unknown. Speed uses the observed value first and GPS edge speed as fallback. The last point has no following sensor interval. Charts omit partly paused intervals and conservatively blank a downsampled interval when a reading is missing. At most 400 points are sent. The comparison overlay aligns attempts by fraction of their GPS distances, an approximation on noisy tracks. It does not synchronize individual landmarks.

## Terrain legs 1.0.0

Activity detail estimates sustained climbs and descents on backcountry and Nordic skis, snowshoes, mountain bikes, hikes, mountaineering outings and trail runs. Separate blocks before smoothing at missing heights or times, part changes, nonpositive or over-30-second intervals, explicit timer interruptions and jumps over 20 vertical metres per second. Apply the activity elevation filter, a five-sample median followed by a five-sample mean, within each block.

A 30 m difference establishes a direction. Keep extending the extreme until a 30 m reversal confirms it. Include the final extreme. Retain legs at least 30 seconds long, with signed net height change and hourly rate from endpoint times. Return the first 100 and the total count. These are estimates of terrain changes. The method cannot identify lift rides, transitions or actual lap boundaries. Smaller rolls can contribute to full-activity gain. This read-time view leaves persisted activity calculations unchanged.

## Garmin trends 1.1.0

Use the provider's calendar date. The default is 28 days through the selected end date. Calendar windows begin one day after subtracting the specified number of months, clamping at month end. All begins at the first usable observation across the seven metrics. Compare each daily mean with the preceding equal number of days except for All. Use daily values through one month, seven-day averages for three months and one year, and calendar month averages for three years. All uses months through five years, quarters through fifteen and years thereafter. Edge buckets may be partial. The overall mean weights recorded days equally even when bucket counts differ. Count valid observations independently by metric and period. Missing days stay blank, including failed windows. Exclude booleans, non-finite values and measurements outside the bounds in `garmin_trends.py`. Sleep duration is stored in seconds and displayed in hours. Body Battery uses the last available daily value. Overnight HRV uses the night's average. Daily summaries also supply resting heart rate, steps and average stress. Sleep summaries supply duration and overall score. No missing day is imputed. A partial current day and unequal coverage can affect the comparison. These readings are independent of Skrita fitness and load calculations.

## Insights 1.1.0

`insights.py` turns stored results into a short daily answer. It is read-only: one SQLite read for activities and loads, one for the Garmin archive, no new tables. Thresholds marked *heuristic* are choices, not published cut-offs.

**Inputs.** Daily load is the sum of scored activity loads (activities without a load add nothing and are counted in `unscored_activities`). A night counts only when Garmin recorded sleep for that calendar day. Garmin also reports a resting heart rate for days without recorded sleep; it is then measured awake and runs several beats higher, so Insights ignores it. The Garmin trends screen still shows every reported value.

**Baseline.** HRV is compared on a log scale and resting heart rate in bpm. The baseline is the mean and SD of the previous 60 days with at least 14 nights. The normal range is ±0.5 SD, a common "smallest worthwhile change". The recent average uses up to 7 nights (at least 3) and is compared with the 60 days before that week.

**Expected reading.** A hard day normally lowers the next night's HRV. For each measurement, ordinary least squares fits deviation from baseline on the loads of the previous two days, using only the year before the morning in question and at least 60 nights. A reading is *unexpected* when it is at least 1 residual SD on the unfavourable side of that prediction. This separates a normal training response from something training does not explain.

| Today | Rule (first match) |
| --- | --- |
| recover | HRV and resting heart rate are both unexpected, or both recent averages are outside the normal range on the unfavourable side and at least one reading is unexpected |
| easy | Recent HRV below range, HRV unexpected, yesterday was a big day, or under 5 hours of sleep |
| ready | HRV read last night, recent HRV in or above range, resting heart rate not above range |
| steady | Anything else, or `ready` when an activity is already recorded today |
| unknown | No recent HRV and no reading last night |

A *big day* is at or above the 80th percentile of this person's active-day loads over three years.

**Patterns.** Three years of nights are compared: after big days against rest days, under 6 hours of sleep against 7 or more, and the latest quarter of bedtimes (rounded to 15 minutes) against the earlier half. Sleep comparisons use only nights after a rest day or a day below the median active load. A pattern is *clear* only with 20 nights in each group, Welch |t| ≥ 3 and the same direction in both chronological halves. Nights are not independent, so t is a filter, not a p-value. The rebound shows mean HRV one to three mornings after a big day when later days stayed under a third of the big-day load, with at least 10 mornings each. All of these are associations.

**Last four weeks.** Weekly training averages and nightly means for 28 days, against the 84 days before and the same 28 days 364 days earlier. A comparison is null unless history covers its whole window. Only recovery, sleep and VO₂ max get better or worse, past fixed steps in `BLOCK`; more training is not labelled better.

**Intensity.** Recorded heart-rate time below 70%, 70–80% and above 80% of heart-rate reserve over 28 days. These are Skrita's zones, not laboratory thresholds. A meta-analysis found polarised training better for VO₂peak mainly in shorter interventions and highly trained athletes, with no advantage on other measures ([2024](https://pmc.ncbi.nlm.nih.gov/articles/PMC11329428/)), so Insights only warns above 20% hard and does not prescribe a split.

**This week.** The range is a multiple of the last four complete weeks' mean load: recover 0.6–0.8, rebuild 1.0–1.25 (under 75% of the preceding 12 weeks), hold 0.85–1.0 (over 130%), otherwise build 0.95–1.1 *(heuristic)*. The acute:chronic workload ratio is not used, because its link to injury is disputed ([critique](https://pmc.ncbi.nlm.nih.gov/articles/PMC7534938)). The longest-run figure is 110% of the longest run in 30 days: in 5,205 runners, sessions beyond that had a higher injury rate ([2025](https://pmc.ncbi.nlm.nih.gov/articles/PMC12421110)). That study measured distance only, so steep trail runs are not captured.

**Focus.** At most three items in a fixed order: recovery, too few nights recorded, sleep under 7 hours, load change, intensity, bedtime spread over 60 minutes, no recorded or logged strength work. Each cites its evidence where there is some.

**Limits.** Wrist HRV is noisy: one validation of an older fēnix found about 10% mean error against ECG ([2025](https://pmc.ncbi.nlm.nih.gov/articles/PMC12367097)), so single nights matter less than averages. Trials of HRV-guided training show small average benefits ([review](https://pubmed.ncbi.nlm.nih.gov/34489178/)). The verdict has not been validated against performance, illness or injury. It is not medical advice.

## Coach 1.1.0

`coach.py` asks a language model to put Insights into words and suggest three days. It is off unless the server runs with `--coach`. No stored result changes, and Skrita still does all the arithmetic, because models are unreliable at it ([study](https://arxiv.org/abs/2406.06464)).

**What is sent.** A text summary: the verdict and its reasons, focus items, the weekly range, four-week comparisons, intensity, clear recovery patterns, the last 14 days (sport, duration, distance, climbing and load of each session; sleep, HRV and resting heart rate), and everything written in the session log for those days, the next seven days and "About you". Activity names, places, tracks and identifiers are not in it, unless the owner writes them in the log. `skrita coach --preview` prints it exactly and sends nothing.

**Tendon advice.** For a tendon problem the owner reports, the prompt follows the tendon-loading programme of a 76-person trial in patellar tendinopathy ([2021](https://pmc.ncbi.nlm.nih.gov/articles/PMC8070614/)): pain up to 3 out of 10, slow strength work as the base, and jumping kept apart from heavy days. The limit for the next morning is a common clinical rule, not a result of that trial.

**Models.** They are tried in this order, and the first acceptable answer is kept:

| Order | Model | Command-line program | Paid by |
| --- | --- | --- | --- |
| 1 | Claude Opus 5.6 | Claude Code | Claude plan |
| 2 | GPT-6.3 Astra | Codex | ChatGPT plan |
| 3 | Claude Fable 5.2 | OpenCode, OpenRouter | per use |

A missing program, an error, a usage limit, four minutes without an answer or two rejected answers moves on to the next. Each program runs in an empty temporary folder with its own sign-in and a minimal environment, and gets the summary through standard input. Claude Code and OpenCode run with tools denied. Codex has no single switch for this, so its shell, apps, browser and web search are disabled and its sandbox is read-only; it still reads the owner's global `AGENTS.md`. Claude Code and Codex are told not to keep the conversation, and the OpenCode session is deleted afterwards. The companies' own retention rules apply.

**Checks.** An answer is rejected, with one second try, unless it has exactly the requested fields and dates, stays within length limits, plans only rest or easy training when today's verdict is `recover` or `easy`, has at most one hard day, and keeps planned runs within the longest-run figure. Numbers in the headline, summary, reasons and warning must appear in the summary that was sent, also when rounded; counts up to 10 are allowed. Numbers inside a session description, such as interval lengths, are the model's own. The checks do not prove that the advice is good or that a number is used correctly.

**When.** Once each day between 5:00 and 18:00, as soon as last night's HRV has arrived, or from 10:00 without it. A failed morning is not retried automatically. Only the newest note is kept, in the library's `coach/` folder, which backups leave out.

## Session log

`session_log.py` stores what the owner writes: sessions the watch missed, planned sessions and a background text. An entry has a day, up to 500 characters, whether it counts as strength, and optionally minutes and worst pain from 0 to 10. Entries are not activities: they have no load and change no total, trend, streak or record. A strength entry in the last four weeks removes the strength reminder from Insights; a planned one does not. The coach reads all of it. The log is in the database, so backups include it.
