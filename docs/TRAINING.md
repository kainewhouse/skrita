# Training configuration and data contract

This is an independent, versioned heart-rate zone load method, not a reproduction of Strava's numbers. The user confirmed configurable HRR zones, weights 1–5 and 42-/7-day smoothing on December 6, 2026. Formulas and interval rules are documented in [ALGORITHMS.md](ALGORITHMS.md#training-load-and-fitness-proposed).

## Personal inputs

A new library has no maximum/resting heart-rate profile. Activities are still processed, but their load is null with `missing_heart_rate_profile`. Never apply the fictional demo's heart rates to a personal library.

Inspect the current configuration:

```sh
.venv/bin/skrita --data-dir data/personal training-settings
```

To change it, save a private JSON file under the ignored library/data directory. The input envelope is a full replacement, protected by the revision returned by the read command:

```json
{
  "expected_revision": 0,
  "plan": {
    "timezone": "America/Denver",
    "profiles": [],
    "zone_lower_bounds": [0.5, 0.6, 0.7, 0.8, 0.9],
    "zone_weights": [1, 2, 3, 4, 5],
    "minimum_hr_coverage": 0.5,
    "fitness_days": 42,
    "fatigue_days": 7
  }
}
```

Add a profile object for each known effective date with `effective_from` (`YYYY-MM-DD`), `resting_bpm`, and `maximum_bpm`. `threshold_bpm` is optional and stored for future methods; the current HRR method does not use it. Use the user's known settings, not estimated values invented by an agent. Dates must be unique, resting HR below maximum, and all numeric inputs finite. Profiles are library-wide in version 1; sport-specific heart-rate profiles are not implemented.

The zone weights set only the scale of load, fitness and fatigue. Multiplying all five by the same number multiplies every trend by it and changes no shape. The default 1–5 reads about 1.7 times higher than Strava's Relative Effort; `[0.58, 1.16, 1.74, 2.32, 2.9]` is close to its scale.

```sh
.venv/bin/skrita --data-dir data/personal training-settings \
  --file data/personal/training-settings.json

.venv/bin/skrita --data-dir data/personal training-series \
  --start 2026-01-01 --end 2026-02-01
```

The settings command processes queued work by default; `--no-process` leaves it to a worker. API clients use the same envelope with `PUT /api/training/settings`. Old `expected_revision` values return HTTP 409; reload before retrying. Previous configurations remain in append-only history and backups. Settings edits invalidate training results and queue new training jobs without rebuilding general metrics, routes, or segments.

## Results and missing data

- `GET /api/activities/{id}/training` distinguishes `pending` processing from a `ready` result whose load may still be null. It reports input hashes/revisions, method version, zone/below-zone/above-maximum seconds, HR coverage, timing basis, and warnings.
- At least 50% valid HR exposure is required by default. Accepted partial exposure is not scaled up to guess the missing portion; its activity result carries `partial_hr_coverage`. A valid all-below-zone activity has zero load, whereas missing/zero HR samples do not create a zero load.
- Timer-event intervals clip exposure and merge overlaps. Device timer totals that imply pauses without locating them yield unknown load with `unlocated_timer_pauses`. This conservative choice needs validation against real device files.
- Profiles apply by the activity's start date in the configured timezone. A whole overnight activity belongs to that date. No profile is extended backward before its effective date.
- `GET /api/training/series?start=...&end=...` uses preceding imported history to initialize the requested window. Optional `sport` produces a separate filtered series. Omit `start` for all dated history through `end`. Both the requested window and the calculation history allow up to 36,600 elapsed days.
- A day containing any activity with unknown/pending load is incomplete. Its aggregate load is null; `known_load` retains the sum of usable contributions, and fitness/fatigue carry forward. Subsequent estimates retain `history_incomplete`. Days without activities count as rest only from the first imported activity onward, assuming that imported history is complete. This does not establish Garmin backfill completeness.
- Form uses yesterday's fitness minus fatigue. The first configured fitness-period days are marked `warm_up`. Before imported history, trends remain null. Undated activities are counted separately.

The phone caches a year in the configured reporting timezone. Training starts with 28 days, loading older ranges on demand. Long charts plot up to about 240 evenly spaced daily readings including both endpoints. The underlying daily recurrence is unchanged. The fixture contains a deterministic shorter synthetic window. Dated settings currently use API/CLI; a native settings editor, richer daily diagnostics, and sport-specific HR histories remain outside this first foundation.

Training trends describe these recorded inputs and this method. No medical readiness or exact Strava equivalence is inferred.

## Functional threshold power (FTP)

If you use a Garmin watch, take FTP and resting heart rate from your own data:

```sh
.venv/bin/skrita --data-dir data/personal physiology --max-hr 185                 # preview
.venv/bin/skrita --data-dir data/personal physiology --max-hr 185 --apply --auto  # save
```

Replace 185 with your own maximum. `--apply` replaces all existing FTP and heart-rate profiles (earlier revisions stay in the history); `--auto` keeps adding later changes. Method: [ALGORITHMS § Profiles from Garmin](ALGORITHMS.md#profiles-from-garmin).

You can also enter a value yourself, from a test or a coach. Use the web **Power** tab, or the command line:

```sh
.venv/bin/skrita --data-dir data/personal power-settings \
  --ftp 250 --from 2026-01-01 --group cycling
.venv/bin/skrita --data-dir data/personal power-curve --sport cycling
```

The number above is only an example. `--group running` sets running power separately. `power-settings` without options prints the current plan; `--file` replaces the whole plan. Changes apply immediately, with no reprocessing.

## Threshold pace

Optional. Threshold pace is roughly the pace you could race for one hour. Enter it in the web Pace tab, or:

```sh
.venv/bin/skrita --data-dir data/personal pace-settings --threshold 300 --from 2026-01-01
.venv/bin/skrita --data-dir data/personal race-predictions
```

The value is in seconds per kilometre. Without one, Skrita estimates it from the previous 90 days of runs; see [ALGORITHMS.md](ALGORITHMS.md#pace-zones-and-race-predictions).
