# Strava replacement feasibility research

Research date: December 5, 2026. Scope: a personal application for activity history, statistics, and segment analysis, with automatic imports from Garmin Connect.

## Conclusion

A personal replacement is feasible if the main objective is analyzing your own activities and comparing your own segment performances. Reproducing Strava's worldwide segment catalog and other athletes' rankings is a different project, with substantial data-access constraints. It should not be a dependency of this application.

The strongest integration option is Garmin's documented **Personal API**, which provides activity data as JSON and FIT through pull requests. This supports a scheduled importer after the device syncs to Garmin Connect. Availability and behavior for your account still require a live check. [Garmin program overview](https://developer.garmin.com/gc-developer-program/overview/)

Proceed with the [initial specification](SPEC.md), starting with a small Garmin integration and segment-matching prototype before building the full interface.

## Current Strava subscriber statistics

This inventory covers analysis relevant to this project, rather than every subscription perk. Basic recording, activity history, and some summary statistics also exist in free Strava; the paid value is largely deeper analysis and comparison. Features vary between the website and mobile app. The [subscription feature catalog](https://support.strava.com/en-us/articles/15402044-what-features-are-included-in-a-strava-subscription) is the starting point, with more recent feature-specific documentation linked below.

| Area | What Strava currently provides | Feasibility for a personal replacement |
| --- | --- | --- |
| Personal segment history | Times, speed or pace, heart rate, power, dates, PRs, and historical trends; detailed graphs over elevation. [Segment results](https://support.strava.com/en-us/articles/15401900-how-do-i-view-my-segment-results-on-strava) | High with your own segment definitions and GPS/sensor recordings. Matching quality needs careful testing. |
| Segment comparison | Compare efforts, including your latest attempt against a PR, with time gaps along the route and map playback. [Effort comparison](https://support.strava.com/en-us/articles/15402094-how-do-i-use-effort-comparison-on-strava) | High for your own efforts. Animated playback can follow basic comparisons. |
| Community rankings and Live Segments | Leaderboards, demographic and time filters, and live comparisons on supported devices. [Subscription features](https://support.strava.com/en-us/articles/15402044-what-features-are-included-in-a-strava-subscription) | Existing Strava rankings are not a viable independent data source. On-device live timing is a separate integration. |
| Relative Effort | A personalized effort score based on heart rate or perceived exertion, with weekly comparisons. [Relative Effort](https://support.strava.com/en-us/articles/15401794-what-is-relative-effort-on-strava) | High for a transparent alternative; identical Strava scores are not promised. |
| Fitness and Freshness | Fitness, fatigue, and form trends derived from training load and/or Relative Effort using an impulse-response model. [Calculation overview](https://support.strava.com/en-us/articles/15402032-how-fitness-freshness-is-calculated) | High for similar trend charts using a documented model. Historical completeness affects usefulness. |
| Training zones | Time in heart-rate, cycling-power, and running-pace zones, with sport and date filters and configurable thresholds. [Training zones](https://support.strava.com/en-us/articles/15401569-training-zones-on-strava) | High when the required streams and thresholds are available. |
| Cycling power analysis | Weighted average power, intensity relative to FTP, training load, power curves, zone distribution, and 25-watt histograms. [Power analysis](https://support.strava.com/en-us/articles/15402161-power) | High for standard calculations from measured power; moderate for estimates. Keep estimated and measured power distinct. |
| Best efforts | Running and cycling records, lifetime and annual comparisons, and power-duration records. Running benchmarks span 400 m through 50 km and use elapsed time. [Running best efforts](https://support.strava.com/en-us/articles/15401661-how-do-best-efforts-work-for-running-on-strava), [cycling power curve](https://support.strava.com/en-us/articles/15401647-how-does-the-power-curve-work-for-cycling-on-strava) | High; no geographic segment catalog is necessary for distance or duration records. |
| Power Skills | Cycling sprinting, attacking, and climbing assessments against benchmarks adjusted for age, gender, and weight. [Power Skills](https://support.strava.com/en-us/articles/15401566-power-skills-on-strava) | Own power trends are feasible. Equivalent population benchmarks need a separate licensed or published dataset. |
| Matched activities | Automatically group repeated routes and show performance changes over time. [Matched activities](https://support.strava.com/en-us/articles/15401955-how-do-i-view-my-matched-activities) | High; uses your own track history. |
| Grade Adjusted Pace | Estimates equivalent flat-ground running pace from gradient; it does not account for technical terrain. [GAP](https://support.strava.com/en-us/articles/15402117-what-is-grade-adjusted-pace-gap-on-strava) | Moderate; use a documented alternative and validate elevation filtering. |
| Training log, goals, and cumulative statistics | Calendar views, period totals, goal progress, and workout/lap analysis. [Subscription features](https://support.strava.com/en-us/articles/15402044-what-features-are-included-in-a-strava-subscription) | High. These are good early features. |
| Running predictions | Estimated 5K, 10K, half-marathon, and marathon times, with historical trends. The current model requires at least 20 outdoor runs in 24 weeks for fresh predictions. [Performance Predictions](https://support.strava.com/en-us/articles/15401591-performance-predictions) | A simpler personal estimator is possible; matching Strava's trained model is not realistic from one person's data. |
| Athlete Intelligence | AI summaries of supported activities and comparisons with relevant past activity data. [Athlete Intelligence](https://support.strava.com/en-us/articles/15401629-athlete-intelligence-on-strava) | Optional. Deterministic comparisons can deliver useful insights first. |
| Personal heatmaps and weather | Maps of your activity coverage and activity weather context. [Subscription features](https://support.strava.com/en-us/articles/15402044-what-features-are-included-in-a-strava-subscription) | Heatmaps are straightforward from your tracks. Weather adds a separate provider and possible cost. |

Route planning, suggested routes, offline maps, coaching/workout recommendations, safety features, and subscription perks are outside the initial analysis scope. Strava also offers a subscriber-only AI connector; it would retain the subscription dependency rather than eliminate it. [Strava AI connector](https://support.strava.com/en-us/articles/15401531-how-do-i-connect-strava-to-an-ai-assistant)

## Why segments do not require a worldwide database

There are three separate inputs:

1. **Definition:** the path, direction, start, and finish of a segment.
2. **Your efforts:** the portions of your recorded tracks that follow that definition.
3. **Community results:** other athletes' recordings and rankings.

The application can produce the first two from your data. Select the beginning and end of a climb or trail section in an existing activity, save that track section, and search your history for matching traversals. Subsequent imports can match automatically. A starting library of perhaps 10–30 favorite segments is a proposed convenience target, not a technical requirement.

The difficult engineering work is reliable matching: distinguishing nearby parallel trails, respecting direction, recognizing repeated laps, handling GPS gaps, and assigning consistent start and finish times. Definitions themselves are small. Open map data may help display roads and trails, but it does not supply Strava's segment boundaries or results.

Automatic suggestions can come later: recurring track sections, repeated climbs, and common full routes. Suggestions should require confirmation so noisy or trivial segments do not fill the library. No claim of compatibility with Strava segment IDs or timing is implied.

### Why not use Strava as the data backend

Strava's API agreement, effective June 1, 2026, restricts applications that compete with or replicate Strava functionality, and limits display of API data to the user who supplied it. This makes that API a poor foundation for this replacement. [API agreement](https://www.strava.com/legal/api)

Separately, the documented list/get segment-effort endpoints require a subscription. Their availability therefore does not solve the objective of removing the subscription. [API reference, SegmentEfforts](https://developers.strava.com/docs/reference/#api-SegmentEfforts)

The design should use Garmin recordings and independently created segments. Do not assume that a personal activity export includes Strava's complete segment catalog, historical leaderboard snapshots, or rights to redistribute platform data.

## Maintaining automatic Garmin uploads

Preferred flow:

```text
Garmin device → Garmin Connect → scheduled Personal API importer
                             → original FIT archive → analysis → app
```

The device-to-Connect workflow stays familiar. The new importer checks for recordings after they reach Garmin Connect. Because Personal API delivery is pull-only, this is background polling, not a documented webhook subscription. [Garmin program overview](https://developer.garmin.com/gc-developer-program/overview/)

Garmin describes the Personal API as intended for individual users accessing their own data. Authentication exchanges a self-generated key for a token. Tokens last up to 24 hours; keys have a selected expiration period of up to a year. The importer must support renewal and key replacement. [Personal API FAQ](https://developer.garmin.com/gc-developer-program/personal/personal-faq/)

Before implementation commitments, verify account/region availability, applicable terms and charges, request limits, pagination, FIT download behavior, historical access, and handling of edited or deleted activities. No authenticated API calls were made during this research, and endpoint-level limits remain unverified.

Garmin's business program is an alternative for a future multi-user product. Its Starter and Enterprise capabilities differ, including delivery mode and historical access; that program is not required as the assumed personal-app path. [Garmin program overview](https://developer.garmin.com/gc-developer-program/overview/)

For migration or recovery, Garmin supports requesting a copy of personal data including fitness activities. Inspect an actual export before promising complete historical FIT coverage. File import is a useful fallback but does **not** satisfy the automatic-sync requirement by itself. [Garmin personal-data export](https://support.garmin.com/en-IE/?faq=q22kMdCbU23NUT2Wmspz16)

An importer running on a Mac can work while the browser is closed, but a sleeping or powered-off Mac cannot poll. It must catch up after waking. Continuous availability requires an always-on host; this is a deployment choice, not a reason to keep Strava.

## Build versus existing tools

Garmin Connect already has its own segments and creation workflow on compatible devices. Its community leaderboard behavior includes device and privacy requirements. This is worth evaluating before recreating features already adequate for your needs; it does not establish an API for importing Garmin's segment catalog into this application. [Garmin segment documentation](https://support.garmin.com/en-CA/aviation/faq/l8JZsm5MAbAqaWs22qHcn5/)

Intervals.icu currently offers Garmin integration, activity analysis, fitness/fatigue/form, and power/heart-rate charts in its free offering. Some extras, including route matching, are in its paid Supporter tier. It is a useful comparison if saving subscription cost is the main motivation. A custom application makes more sense when private segments, custom reporting, and ownership of the workflow are priorities. [Intervals.icu features and pricing](https://www.intervals.icu/)

## Effort and operating costs

Planning estimate, not a delivery commitment: allow roughly **4–8 focused developer weeks** for a useful personal app with import, analysis, a usable interface, and robust personal segments. A small proof of concept should take days; polished mobile behavior, difficult GPS cases, and additional sports can extend the work substantially.

Running on an existing Mac can avoid a new hosting bill. Backups, map service usage, any applicable API charges, and maintenance still need to be accounted for. Current account-specific Garmin pricing/terms and map-provider costs have not been established. Development effort will likely exceed the monetary value of several years of subscription savings; customization and control are the stronger reasons to build.

The feasibility verdict becomes conditional if other athletes' Strava rankings or exact Strava segment continuity are essential. Confirm those priorities before treating the app as a complete replacement.
