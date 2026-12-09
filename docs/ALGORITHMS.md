# Calculation and matching methods

The method strings and versions are part of stored results. All quantities use SI units. These methods are independently specified; numerical equality with Strava is not a target.

## Parsing and canonical data

Sample order is retained. UTC timestamps must include an offset; naive timestamps fail instead of assuming a timezone. Original device-local timezone is not yet extracted from FIT; reporting uses an explicit IANA timezone. Non-monotonic samples flag the activity, prevent automatic records, and remain in the archive for diagnosis.

GPX track segments are separate continuity parts. Separate GPX tracks/routes become separate activities. GPX routes with no time remain geometry only. TCX activities become canonical sessions; laps are preserved, additional tracks within a lap break continuity, while consecutive lap boundaries can connect if timestamps permit. FIT activity bounds are wall-clock bounds from recorded evidence (parser 1.1.0): the start is the session `start_time`, widened in single-session files to an earlier timed record or timer event (observed in alpine skiing); the end is the latest of the session's last timed record, last timer event, and `start_time + total_elapsed_time`. The session `timestamp` is when the summary was written: in real Garmin files it is minutes to hours after the last record, so it never sets the end unless nothing else bounds the session, and it only helps assign records in multi-session files. A session's record window is `[start_time, max(timestamp, start_time + total_elapsed_time)]`, clipped (end-exclusive) at the next session's start; an unclipped shared endpoint can bound both sessions without counting the adjacent interval twice. Timestamps more than seven days from the session start (observed: a corrupt summary written a century late) are ignored for bounds with `implausible_timestamp_ignored`. Reparse treats each leg's start as its identity, so a refined end does not require explicit session mapping. Unknown/developer FIT fields remain recoverable from the original but are not all normalized.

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
| Ascent/descent | Device totals only. No unfiltered altitude sum is promoted as corrected elevation. |

A valid interval has both timestamps, increasing time, matching continuity part, and duration at most 30 seconds. Longer gaps are never interpolated and always split best-effort and sensor windows; the only exception is that total distance keeps a recorded-odometer increase across a gap (analysis 1.2.0), since that distance was measured rather than inferred. The last sample has no assumed duration. Missing values are not zero; real zero power/cadence counts, while zero heart rate is treated as absent for averaging.

Distance resets fall back to GPS with a warning, and distance efforts become ineligible. Implausible interval speeds (including across bridged gaps) split distance continuity, are excluded from the total, and invalidate distance records. Device totals include such jumps, so activities with GPS glitches or vehicle travel recorded under a foot sport are lower than the device total by design. Current broad anomaly ceilings are 15 m/s running, 12 m/s walking/hiking, 45 m/s cycling (including assisted/indoor), and 100 m/s for other profiles. These are provisional quality gates, not sport performance models or calibrated device corrections.

Distance coverage is accepted interval seconds (including bridged recorded-distance gaps) / elapsed seconds, bounded to one. Sensor coverage uses valid exposure / timer or elapsed. If timer total exists but pause positions do not, samples cannot be placed precisely inside that timer; coverage is bounded and the method label indicates available inputs. This remains a validation point for TCX/FIT devices that omit timer events.

Geometry-only tracks do not produce timed distances or best efforts. Track geometry is still retained and can define a segment. Summary-only activities can use source distance totals. If only part of a timed track is valid, its derived distance is partial and clearly flagged, not silently replaced by a different number.

## Best efforts and records

Distance targets currently include 400 m, 1 km, one mile, 5 km, 10 km, half marathon, and marathon. Search each continuous distance/time block separately. Piecewise-linear distance interpolation yields candidate windows at both start knots and shifted finish knots. Stops inside a window count in elapsed time; a start at a stationary distance uses departure and a finish uses arrival. Tie order is deterministic.

Power durations are 5, 30, 60, 300, and 1,200 seconds. Piecewise-constant power is integrated into cumulative work. Candidate starts include sample boundaries and boundaries shifted backward by the target duration, which catches optima between sample timestamps. Missing power, a gap, or an explicitly paused timer breaks the window. A measured zero does not break it.

Only complete valid windows yield efforts. An activity may have a valid effort outside an unrelated gap, while a window spanning that gap is rejected. Sport categories are separate, including recognized indoor/assisted categories. Unclassified (`other` or numeric GPX type) sports produce review-only efforts. Reversible sport overrides are available through the API/CLI; they preserve decoded source values and trigger reanalysis with the effective category.

Personal records use the minimum eligible distance time or maximum eligible power for each sport/kind/target. Ties use earliest effort timestamp then stable ID. Exclusions and activity tombstones are applied at query time. Annual rankings are not yet exposed, but timestamps and individual effort rows support them.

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

**Per-activity heart-rate load** (`hr_zone_load`, version 1.0.0). Sum of minutes in each zone multiplied by a zone weight. Confirmed configurable default: 1, 2, 3, 4, 5 for zones 1–5. Activities with heart-rate coverage below 50% produce no load and an `insufficient_hr_coverage` warning; they are never treated as zero.

**Optional power load** (rides with power). A separate series using weighted power and dated FTP history, never mixed into the heart-rate series. *Open:* whether this is needed ([roadmap item 13](ROADMAP.md)).

**Daily series.** One value per local calendar day in the reporting timezone: the sum of that day's activity loads. A day with no activities is a known rest day only after the first imported activity. A day containing an activity without usable load is marked `incomplete`, not zero.

**Fitness, fatigue, form.** Exponentially weighted averages of the daily series:

- `fitness_t = fitness_(t-1) + (load_t − fitness_(t-1)) / 42`
- `fatigue_t = fatigue_(t-1) + (load_t − fatigue_(t-1)) / 7`
- `form_t = fitness_(t-1) − fatigue_(t-1)` (yesterday's values, so today's workout does not change today's form)

Confirmed configurable smoothing periods are 42 and 7 days; no Strava constants are claimed. Both series start at zero on the first imported day, and the first 42 days are flagged `warm_up`. Incomplete days carry the previous values forward with a flag rather than counting as rest. A persistent `history_incomplete` flag records that missing input still affects later estimates. Days before the first imported activity have null trends; zeros initialize the first imported day only. Requested date windows use earlier imported history for initialization, not a new zero at the window boundary. Rest-day inference assumes the imported history is complete; it is not evidence of Garmin backfill completeness.

These values describe training trends. They do not establish medical readiness.

## Moving time, elevation, splits, GAP and chart streams (planned)

**Status: planned, not implemented (roadmap item 6).** This is the design drafted on 2026-12-08. No code, metric or endpoint below exists yet. Thresholds are provisional until they have been compared with Garmin `movingDuration` / `elevationGain` on a restored copy of the real library (aggregate results only, in VALIDATION.md). Implementing it will bump ANALYSIS_VERSION to 1.3.0. Existing metric names stay unchanged.

- **Moving time** (`moving_time_s`, `average_moving_speed_mps`, `average_moving_pace_s_per_km`). Uses the same valid intervals as distance (at most `MAX_GAP_S`, same continuity part, below the sport speed ceiling), clipped to timer intervals. An interval is moving when its speed is at or above a sport-specific stop threshold. Speed is measured over a centred 10 s window: the difference in recorded distance, or the straight-line GPS displacement when there is no recorded distance, so GPS jitter while standing still is not counted as movement. Proposed thresholds: 0.5 m/s for foot sports and skiing, 1.0 m/s for cycling, 0.5 m/s for everything else. A run of slow intervals counts as a stop only if it lasts at least 5 s. A bridged recorded-distance gap counts as moving (timer-clipped) when its average speed is above the threshold. Without motion data, moving time falls back to timer time, and the method label says so. Average moving speed = `distance_m / moving_time_s`.
- **Elevation** (`elevation_gain_m`, `elevation_loss_m`). The device totals stay as `device_ascent_m` / `device_descent_m`. Smoothing: a 5-sample median filter to remove spikes, then a centred moving average, then a dead-band (hysteresis) accumulator. The dead-band threshold depends on altitude noise (barometric vs GPS) and will be tuned on aggregate real data. Altitude change across a gap counts only if the timer ran through the gap. The smoothed profile feeds the charts and the grades.
- **GAP** (`average_gap_pace_s_per_km`). Uses the Minetti et al. (2002) energy-cost-of-running polynomial: C(i) = 155.4i^5 − 30.4i^4 − 43.3i^3 + 46.3i^2 + 19.5i + 3.6 J/kg/m, with the grade i taken from smoothed elevation over a centred distance window. Equivalent flat speed = speed × C(i)/C(0). This is not Strava's proprietary GAP. Foot sports only: running, trail_running, walking, hiking.
- **Splits** (per km and per mile, plus a final partial split). Each split has elapsed and moving time, moving pace, GAP, smoothed elevation change, and duration-weighted heart rate and cadence. Splits are cut along the distance blocks. Paused or gap time is not added to elapsed time inside a split.
- **Chart streams**. A new endpoint returning aligned series downsampled to at most 2,000 points (by time and by distance): smoothed elevation, pace, GAP, heart rate, cadence, power, latitude and longitude. The existing `/stream` endpoint stays unchanged.

## Not implemented

Estimated moving time, derived splits, corrected elevation, sport-specific HR profiles, power/pace zones, power load, GAP, population comparisons, race predictions, maps/tiles, and live device timing. Library-wide dated HRR zones, zone load and fitness/fatigue/form are implemented as described above. Canonical samples, laps, timer intervals, result provenance, and versioned jobs provide extension points for these features when priorities are known.
