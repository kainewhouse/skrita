# Skrita UI specification (iPhone first, web second)

What each main screen shows and does. Derived from a walkthrough of the owner's Strava iPhone app and website on 2026-12-08; Skrita copies the information and structure the owner uses, not Strava's branding or visual design. Social features (feed, kudos, comments, followers, clubs, challenges, sharing cards) are out of scope by the owner's decision. Statistic methods live in [ALGORITHMS.md](ALGORITHMS.md); parity status in [PARITY.md](PARITY.md); build order in [ROADMAP.md](ROADMAP.md).

Navigation: tab bar **Home · Activities · Training · Settings** (Records and Segments move inside Home and Activity detail).

## 1. Home (Strava: You → Progress)

A scrolling stack of cards. Each card opens a drill-down. Sport filter (All, or one sport) applies to cards where it makes sense.

| Card | Shows | Drill-down |
| --- | --- | --- |
| This week | Distance, elevation gain, moving time for the current week; 12-week line chart of the chosen metric | **Progress**: metric chips (distance, elevation, time, activity count), total for range with % change vs the prior equal range, chart, range buttons 7D / 1M / 3M / 6M / YTD / 1Y, optional compare-date-range overlay |
| Streak | Consecutive weeks with at least one activity | Streak history (current and longest, by week) |
| Training log | This week and last week as dots per day, colored by sport, sized by duration | Training log (§4) |
| Fitness | Current fitness score, change over the past month, small trend chart | Fitness & Freshness chart (fitness, fatigue, form) with range and sport filters |
| Relative Effort | This week's total vs the athlete's usual weekly range (band), day-by-day cumulative line, last week's total | Weekly effort chart over ~12 weeks with range band; list of the week's activities with their scores |
| Training zones | Zone with most time over the past month, change; zone bar summary | Time in each heart-rate zone for the chosen range |
| Best efforts | Most recent PR medals (distance or power), with value and sport | **Best efforts**: distance chips (400 m, ½ mi, 1 K, 1 mi, 2 mi, 5 K, 10 K, 15 K, 10 mi, 20 K, half, 30 K, marathon, 50 K; power durations for rides); all-time best with date and 2nd/3rd; chart of every effort over time; filter by year; per-activity list with yearly-best badges; Top 10 tab |
| Monthly activities | Time this month vs last month | Cumulative this-month vs last-month line chart, overall and per sport (time, distance, elevation, count) |
| Performance predictions | Predicted race times (5 K first) and trend | Later; needs a documented method |
| Data sources | Garmin sync state, last sync, Sync now | Settings |

Not carried over: Suggested Goal and Power Skills (population benchmarks) for now; Month in Sport animated recap.

## 2. Activities list (Strava: You → Activities)

- Search and filter bar: keyword, sport, date range, tags (race, workout, long run, commute, recovery).
- Infinite scroll, newest first. Each card: title, date and start time, device, place name, then distance, elevation gain, moving time (pace for foot sports), PR/achievement count, and the header image: map preview of the track, or the first photo if the activity has photos.
- Tapping a card opens Activity detail.

Confirmed by the owner on December 9, 2026: the scrollable Activities cards must include an actual map **with the recorded activity track overlaid**, visible without opening detail. On iPhone use a non-interactive MapKit preview so scrolling and card taps work normally; show start/finish and preserve recording gaps. Load previews lazily with bounded requests/cache rather than downloading every recording. Activities without GPS show an honest no-track state. A cached summary without a map must not imply the preview is available offline. Photos may later add another preview, but map/track access remains available.

Visual direction: dark forest and green. The owner approved the ascending switchback/S icon in mint and deep green on a near-black forest square on December 9; see [icon notes](design/ICON.md).

## 3. Activity detail

**Header (full width, top ~45% of screen):** a horizontally swipeable carousel. Page 1 is the map with the track (start/finish markers, PR segment markers); pages 2…n are the activity's photos. Page dots indicate count. Tapping the map opens a full-screen map; tapping a photo opens a full-screen photo viewer.

**Top bar:** back · bookmark (later) · **⋯ menu**.

**⋯ menu (activity actions):**
1. **Export track** → GPX (default), TCX, original file (FIT as recorded), KML, GeoJSON, CSV of samples. iPhone: share sheet (Files, AirDrop, apps). Web: download.
2. Add photos (photo picker; also imported from Garmin when the API provides them).
3. Edit name, sport, description, private notes.
4. Later: crop, split, correct elevation, correct distance, create segment, save as route, hide map start/end, delete.

**Body (scrolls under the header):**
- Title, date, start time, place, device.
- Headline grid: distance, elevation gain, moving time, average pace (foot) or speed (ride), average GAP (foot), calories; secondary: elapsed time, average and max heart rate, cadence, power.
- Weather at start (condition, temperature, feels like, humidity, wind) when available.
- Matched route summary: “N activities on this route”, this one vs others, link to the comparison.
- Top results: PRs and top-3 times on segments and best efforts.
- **Splits** per mile/km: pace, GAP, elevation change, heart rate.
- **Charts** (linked, shared distance axis, scrubbing highlights the map position): elevation profile, pace (and GAP), heart rate, cadence, power; each toggleable.
- **Laps** table: distance, time, pace, GAP, heart rate.
- **Zones**: time in heart-rate zones (and GAP pace zones for runs, power zones for rides).
- **Relative Effort** for the activity with the week's context.
- **Segments**: name, time, distance, pace, GAP, elevation difference, heart rate, PR rank.
- **Best efforts** in this activity: distance, time, pace, heart rate, elevation change.

## 4. Training

- **Training log**: rows per week (total distance or time), columns per weekday, bubbles sized by distance or time and colored by sport, activity name under each; jump to any month and year; sport and tag filters.
- **Calendar year view**: month tiles with hours and daily bars; year totals (hours, distance, PRs, activities); year switcher.
- **Fitness & Freshness** and **zones settings** (existing training work).

## 5. Statistics summary (web profile "My Stats" equivalent, also reachable from Home)

Per sport: last 4 weeks (activities/week, distance/week, time/week, elevation/week), year-to-date totals with year picker, all-time totals, all-time best efforts list. Weekly or monthly bar chart of distance, time, or elevation over the last year.

## Platform notes

- Maps: Apple MapKit on iPhone (no third-party tile account); the web view keeps the SVG outline until a tile provider is chosen.
- Photos are stored as originals in the library (content-hashed, like recordings) with generated thumbnails; EXIF location is kept private and never exported unless asked.
