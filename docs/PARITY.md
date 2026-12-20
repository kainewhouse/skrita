# Strava parity checklist

Living status of each Strava statistic or screen against Skrita. [RESEARCH.md](handoff/RESEARCH.md) is the dated feature research with Strava sources; this file tracks what is built. Exact numeric agreement with Strava is not a goal (see SPEC.md); the goal is a documented, comparable statistic.

Status: **done**, **partial**, **planned** (method documented, not built), **missing**, **out of scope**. "Used" was filled from a walkthrough of the owner's Strava app and website on 2026-12-08: **yes** = on screens the owner uses, **no** = social or not wanted. Screen layouts are in [UI_SPEC.md](UI_SPEC.md).

## Training analysis (subscription)

| Strava feature | Status | Skrita today / plan | Method | Used |
| --- | --- | --- | --- | --- |
| Fitness & Freshness (fitness, fatigue, form) | done (synthetic only) | Independent configurable 42-/7-day recurrence, missing-data flags, API and provisional iPhone chart; not numeric Strava parity. | [ALGORITHMS § Training load and fitness](ALGORITHMS.md#training-load-and-fitness-proposed) | yes |
| Relative Effort | done (synthetic only) | Independent HRR zone-weighted score, versioned settings and coverage; not labelled Strava Relative Effort. iPhone Home weekly load vs usual range (25th–75th percentile of 12 prior weeks) with cumulative lines. | Same section; [ALGORITHMS § Home cards](ALGORITHMS.md#home-cards-and-progress-home-method-100) | yes |
| Training zones (heart rate, power, pace) | partial | Dated library-wide HRR profiles, five configurable zones, time in zones. Power zones and grade-adjusted running pace zones are done. Sport-specific HR zones remain missing. | [TRAINING.md](TRAINING.md), [ALGORITHMS § Pace zones](ALGORITHMS.md#pace-zones-and-race-predictions) | yes |
| Power: weighted average power, intensity, training load, FTP | done | Weighted power, intensity, per-activity load, seven zones and dated FTP for cycling and running; iPhone and web. Monthly 20-minute estimates are shown, never applied. No power-based fitness trend. | [ALGORITHMS § Power analysis](ALGORITHMS.md#power-analysis-power-method-100) | yes (rides) |
| Power curve | done | 31 durations from 1 s to 6 h per activity and per sport with date ranges; iPhone and web. Windows do not cross pauses. | Same | yes (rides) |
| Grade Adjusted Pace | done | Independent Minetti running-cost GAP, coverage and grade limits; iPhone headline/splits/charts. Not Strava GAP. | [Methods](ALGORITHMS.md#moving-time-elevation-splits-gap-and-chart-streams-planned) | yes |
| Performance predictions | done | 5K, 10K, half and marathon from the last 90 days of runs with Riegel's formula on grade-adjusted efforts; source run always shown; iPhone and web. Not Strava's model. | [ALGORITHMS § Pace zones and race predictions](ALGORITHMS.md#pace-zones-and-race-predictions) | yes |
| Power Skills (population benchmarks) | out of scope | Needs population data. | | shown, low priority |

## Records and comparisons

| Strava feature | Status | Skrita today / plan | Method | Used |
| --- | --- | --- | --- | --- |
| Running best efforts | partial | 400 m, 1 km, mile, 5K, 10K, half, marathon. Missing ½ mile, 2 mile, 15K, 10 mile, 20K, 30K, 50K. No yearly view. | [ALGORITHMS § Best efforts](ALGORITHMS.md#best-efforts-and-records) | yes |
| Cycling best efforts | partial | Same distance and power targets, separated by sport. | Same | yes |
| Matched activities (repeated routes) | done (synthetic only) | Explore routes lists repeated whole paths, month counts and outings. Activity detail has a bounded route history. Not validated on labelled real tracks. | [ALGORITHMS § Whole routes](ALGORITHMS.md#whole-routes) | yes |
| Personal segment efforts and PRs | done (synthetic only) | Backend plus iPhone/web current-definition effort ranks, exclusions and timing bounds. Manual iPhone trimming and repeat-based suggestions use original sample indices. Real-track accuracy still needs labels. | [ALGORITHMS § Personal segments](ALGORITHMS.md#personal-segments) | yes |
| Segment effort comparison and time gap | partial | Personal timeline, activity drill-down, selected time delta and scrubbable charts overlaid against a top-three effort. No time-gap replay. | [Personal segment profiles](ALGORITHMS.md#personal-segment-results-and-profiles-100) | yes |
| Community leaderboards, Live Segments | out of scope | | | no |

## Activity detail

| Strava feature | Status | Skrita today / plan | Method | Used |
| --- | --- | --- | --- | --- |
| Distance, elapsed time, timer time | done | | [ALGORITHMS § Timing](ALGORITHMS.md#timing-distance-and-sensors) | yes |
| Moving time and moving pace | done | Timer-clipped motion estimate with sport thresholds; iPhone headline. Garmin comparison on a restored copy; methods differ. | Same | yes |
| Elevation gain | done | Median/mean/hysteresis filtered gain/loss plus separate unchanged device totals; no terrain correction. | Same | yes |
| Heart rate, cadence, power averages | done | Time-weighted. | Same | yes |
| Laps | done | Original device laps plus separate derived lap moving/pace/GAP, HR/cadence/power, coverage and warnings on iPhone/web. Lap method 1.0.0 is synthetic-validated. | | yes |
| Sport-specific activity detail | partial | Backcountry climb, resort run/lift and run/walk summaries, estimated climbs and descents, plus available cycling, running, swimming and strength fields. Provider metrics remain separate from library records. | [Terrain](ALGORITHMS.md#terrain-legs-100) and [Garmin](GARMIN.md#what-the-iphone-uses) | yes |
| Distance splits | done | Km/mile splits, partials, moving pace, GAP, elevation change, HR/cadence; iPhone table. Gaps/pauses reset blocks. | Same | yes |
| Map | partial | iPhone activity-card previews, MapKit standard and satellite views, route fitting and full-screen view with track/start/finish and chart-selected position; web SVG outline. Segment markers remain. | | yes |
| Interactive charts | partial | Bounded aligned server streams; linked iPhone and web distance charts for elevation, pace/GAP, HR, cadence and power; selection highlights the track. iPhone adds speed, distance windows and elevation scaling to the plotted range. Training, Garmin trends, power and personal history support calendar windows. | Same | yes |
| Pace zones (GAP-based, six zones) | missing | Needs GAP. | | yes |
| Calories | done (device value) | iPhone shows source calories when present; no inferred calorie formula. | | yes |
| Photos on activities, swipeable with the map | partial | Native picker, photo strip below the map, full-screen viewer and cover ordering implemented; adding and deleting confirmed on a physical iPhone. Cards retain map/track with photo badge. Web viewing, upload, ordering and delete are implemented. Garmin media import remains. | | yes |
| Export GPX and other track formats | done | `GET /api/activities/{id}/export/{gpx,tcx,kml,geojson,csv,original}`; web detail has an Export selector; iPhone ⋯ menu → Export track opens the share sheet. GPX/KML/GeoJSON need GPS (409 otherwise); GPX carries hr/cad but not power (TCX does). | | yes |
| Edit actions: crop, split, correct elevation/distance, hide map ends | missing | Later. | | yes |

## Profile and training log

| Strava feature | Status | Skrita today / plan | Method | Used |
| --- | --- | --- | --- | --- |
| Weekly, monthly, yearly, all-time totals | partial | `/api/summary`; iPhone Home this-week totals with 12-week chart and monthly totals (`/api/home`). No yearly/all-time screen yet. | [ALGORITHMS § Home cards](ALGORITHMS.md#home-cards-and-progress-home-method-100) | yes |
| Training log calendar | partial | Stored-result weekly/day and year/month API plus native view; missing metrics explicit, sport filters. Tapping an activity opens it. Tag model and physical-phone review remain. | [ALGORITHMS](ALGORITHMS.md#training-log-and-calendar-method-100) | yes |
| Goals | missing | | | shown, low priority |
| Progress over a range with % vs prior period and compare range | partial | `/api/progress` and iPhone Progress drill-down: 7D/1M/3M/6M/YTD/1Y, four metrics, % vs prior equal range. Compare-date-range overlay missing. | [ALGORITHMS § Home cards](ALGORITHMS.md#home-cards-and-progress-home-method-100) | yes |
| Monthly cumulative, this month vs last | done | iPhone Home card and drill-down; time, distance, elevation, count; sport filter. | [ALGORITHMS § Home cards](ALGORITHMS.md#home-cards-and-progress-home-method-100) | yes |
| Recent PR and achievement list | partial | Activity detail shows current best/segment effort ranks and native top-three cards; Home lists the five most recent current-library rank-1 best efforts; list cards and web rows show a current-library PR count. No historical-achievement timeline. | [ALGORITHMS § Current-library PR count](ALGORITHMS.md#current-library-pr-count-activity-lists) | yes |
| Activity search and filters (keyword, sport, tags) | partial | Keyword, sport and date-range search with keyset pages (`/api/activities/search`), iPhone infinite scroll and web “Load more”. No tags (no tag model). | [ARCHITECTURE § Activity search](ARCHITECTURE.md#activity-search-and-pagination) | yes |
| Streaks | done | Weekly streak (Monday weeks in the requested timezone): current, longest and recent runs on iPhone Home. | [ALGORITHMS § Home cards](ALGORITHMS.md#home-cards-and-progress-home-method-100) | yes |
| Personal heatmap | missing | | | |
| Weather | missing | Needs an external provider. | | yes |
| Athlete Intelligence (AI summaries) | out of scope | | | no |
