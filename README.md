# Skrita

A private training log that runs on your own Mac. Skrita collects your recorded activities, calculates statistics you can check, and shows them in an iPhone app.

<p>
  <img src="docs/images/home.jpg" width="200" alt="Home screen with today's training advice, this week's totals and a weekly distance chart">
  <img src="docs/images/coach.jpg" width="200" alt="Coach's note with a short summary and a plan for the next three days">
  <img src="docs/images/activities.jpg" width="200" alt="Activities list with a mountain bike ride, a map of its route and a memory from a year ago">
  <img src="docs/images/activity.jpg" width="200" alt="One ride with its route map and photos">
  <img src="docs/images/training.jpg" width="200" alt="Training screen with a chart of fitness and fatigue over 28 days">
</p>

*All screenshots show the built-in demo, which is fictional.*

## What it does

- **Imports by itself.** New activities arrive from Garmin Connect about every 15 minutes, with your full history on the first run. You can also add FIT, GPX and TCX files by hand.
- **Shows each activity in detail.** Map, splits, laps, heart-rate zones, linked charts and photos.
- **Tracks training over time.** Weekly totals, a training calendar, and fitness, fatigue and form from your own heart-rate zones. With a power meter: power curve, zones and FTP history.
- **Says what to do with it.** A daily readiness call, a load range for the week, and what affects your own recovery, with the reasons and sources shown.
- **Can write you a daily note.** Optional and off by default: an AI model puts the numbers into words and suggests three days of training. This is the only feature that sends health data to an AI service.
- **Compares you with yourself.** Best efforts, repeated routes, and segments you define.
- **Keeps your data yours.** Original files are stored unchanged, you can export any track, and backups can be verified. There is no Skrita account, cloud or tracking.
- **Explains its numbers.** Every method is [written down](docs/ALGORITHMS.md), and missing data is shown as missing instead of being guessed.

## Before you try it

This is a personal project, built for one person's use. Be aware that:

- It is for **one user**. There are no accounts, followers or public leaderboards.
- You **host it yourself** on a Mac, which must be awake to sync.
- Automatic import needs **your own Garmin Personal API key**. Without one, you import files by hand.
- The iPhone app is not in the App Store. You **build it in Xcode** (iOS 17 or later), and using it on a real phone needs [a private HTTPS connection](docs/MOBILE.md#network-access) to your Mac.
- Segment and route matching is tested on synthetic recordings only. Its accuracy on real ones has [not been measured yet](docs/MATCHING_REVIEW.md).

## Try the demo

The demo creates three fictional rides. It needs Python 3.12–3.14, but no Garmin account.

```sh
git clone https://github.com/kainewhouse/skrita.git
cd skrita
python3.13 -m venv .venv
.venv/bin/python -m pip install -r requirements.lock
.venv/bin/python -m pip install -e .
.venv/bin/skrita --data-dir data/demo demo
.venv/bin/skrita --data-dir data/demo serve
```

Open <http://127.0.0.1:8765> for the web interface, and stop the server with Ctrl+C.

To see the iPhone app, open `mobile/ios/Skrita.xcodeproj` in Xcode and run it in a simulator. It starts with its own built-in demo, so it does not need the server.

To use it with your own activities, continue with [installation and operation](docs/OPERATIONS.md) and [Garmin sync](docs/GARMIN.md).

## How it is built

A Python server (FastAPI and SQLite) imports the files, does all calculations and serves a small web interface. The iPhone app is written in SwiftUI and displays the server's results, with an offline copy of the activity list.

| Document | Contents |
| --- | --- |
| [Operations](docs/OPERATIONS.md) | Installation, command line, backups, tests |
| [API](docs/API.md) | HTTP endpoints |
| [Architecture](docs/ARCHITECTURE.md) | Storage, jobs, versioning |
| [Algorithms](docs/ALGORITHMS.md) | How every number is calculated |
| [Validation](docs/VALIDATION.md) | What has been checked, and against what |
| [iPhone app](mobile/ios/README.md) | Building and testing the app |
| [Roadmap](docs/ROADMAP.md) | What is done and what is next |
| [Project notes](docs/handoff/README.md) | Development log, original specification and research |

Skrita is an independent project. It is not affiliated with or endorsed by Garmin or Strava.

## License

[MIT](LICENSE)
