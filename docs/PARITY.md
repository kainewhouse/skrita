# Strava parity checklist

Living status of each Strava statistic or screen against Skrita. [RESEARCH.md](../RESEARCH.md) is the dated feature research with Strava sources; this file tracks what is built. Exact numeric agreement with Strava is not a goal (see SPEC.md); the goal is a documented, comparable statistic.

Status: **done**, **partial**, **planned** (method documented, not built), **missing**, **out of scope**. "Used" is filled from the user's actual Strava profile ([roadmap item 5](ROADMAP.md)); blank means not yet confirmed.

## Training analysis (subscription)

| Strava feature | Status | Skrita today / plan | Method | Used |
| --- | --- | --- | --- | --- |
| Fitness & Freshness (fitness, fatigue, form) | done (synthetic only) | Independent configurable 42-/7-day recurrence, missing-data flags, API and provisional iPhone chart; not numeric Strava parity. | [ALGORITHMS § Training load and fitness](ALGORITHMS.md#training-load-and-fitness-proposed) | |
| Relative Effort | done (synthetic only) | Independent HRR zone-weighted score, versioned settings and coverage; not labelled Strava Relative Effort. | Same section | |
| Training zones (heart rate, power, pace) | partial | Dated library-wide HRR profiles, five configurable zones, time in zones. Sport-specific HR, power and pace zones remain missing. | [TRAINING.md](TRAINING.md) | |
| Power: weighted average power, intensity, training load, FTP | missing | Measured power and work are stored. | | |
| Power curve | partial | Best power at 5 s, 30 s, 1 min, 5 min, 20 min only. | [ALGORITHMS § Best efforts](ALGORITHMS.md#best-efforts-and-records) | |
| Grade Adjusted Pace | missing | Needs elevation filtering. | | |
| Performance predictions | missing | | | |
| Power Skills (population benchmarks) | out of scope | Needs population data. | | |

## Records and comparisons

| Strava feature | Status | Skrita today / plan | Method | Used |
| --- | --- | --- | --- | --- |
| Running best efforts | partial | 400 m, 1 km, mile, 5K, 10K, half, marathon. Missing ½ mile, 2 mile, 15K, 10 mile, 20K, 30K, 50K. No yearly view. | [ALGORITHMS § Best efforts](ALGORITHMS.md#best-efforts-and-records) | |
| Cycling best efforts | partial | Same distance and power targets, separated by sport. | Same | |
| Matched activities (repeated routes) | done (synthetic only) | Backend and minimal UI. Not validated on real tracks. | [ALGORITHMS § Whole routes](ALGORITHMS.md#whole-routes) | |
| Personal segment efforts and PRs | done (synthetic only) | Backend. Segments are created by sample index, not from a map. | [ALGORITHMS § Personal segments](ALGORITHMS.md#personal-segments) | |
| Segment effort comparison and time gap | missing | | | |
| Community leaderboards, Live Segments | out of scope | | | |

## Activity detail

| Strava feature | Status | Skrita today / plan | Method | Used |
| --- | --- | --- | --- | --- |
| Distance, elapsed time, timer time | done | | [ALGORITHMS § Timing](ALGORITHMS.md#timing-distance-and-sensors) | |
| Moving time and moving pace | missing | Strava's headline pace uses moving time, so displayed pace will differ until this exists. | | |
| Elevation gain | partial | Device totals only; no correction. | | |
| Heart rate, cadence, power averages | done | Time-weighted. | Same | |
| Laps | done | Device laps kept. | | |
| Distance splits | missing | | | |
| Map | missing | SVG outline only; no tiles. | | |
| Interactive charts | missing | | | |

## Profile and training log

| Strava feature | Status | Skrita today / plan | Method | Used |
| --- | --- | --- | --- | --- |
| Weekly, monthly, yearly, all-time totals | partial | `/api/summary` with explicit timezone. No UI comparisons. | | |
| Training log calendar | missing | | | |
| Goals | missing | | | |
| Streaks | missing | | | |
| Personal heatmap | missing | | | |
| Weather | missing | Needs an external provider. | | |
| Athlete Intelligence (AI summaries) | out of scope | | | |
