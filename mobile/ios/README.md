# Skrita for iPhone

The native iPhone app, written in SwiftUI. Shared activity processing remains in the Python backend; the phone does not implement a second set of statistics or matchers.

## Current scope

- Typed API models, capability/version handshake, stable server library identity.
- Activities with keyword/sport/date search and progressive server pages (capability `activity_search`), their available metrics/quality flags, personal records, segment list and connected effort history, processing/sync status, and a Training chart backed by the server's versioned daily series.
- Activity photo picker, metadata-free previews, map and photo strip and cover ordering (capability `activity_photos`); photo bytes stay in memory. Adding and deleting a photo has been confirmed on a physical iPhone.
- Activity actions include display-only renaming, restoring the original name, and selecting a personal segment on a track. Home → Explore routes and segments shows recurring outings and reviewable suggestions. See [the mobile guide](../../docs/MOBILE.md).
- Fictional bundled demo library generated from the real backend API. It covers every main screen.
- Atomic, versioned offline snapshot of the activity list/metrics, records, segments and status. Refresh failures retain the last complete snapshot and display its timestamp. Segment effort history currently needs a connection.
- Keychain storage for the personal-server access token; no Garmin credentials enter this app.
- HTTPS plus bearer token for physical phones. The simulator alone can use HTTP on localhost/127.0.0.1. Redirects are rejected; certificate validation uses the platform defaults.
- Foreground Files import into the backend's existing original archive and job pipeline. Uploads are capped at 100 MiB and accept uncompressed FIT/GPX/TCX. Imports do not imply processing has completed; refresh to see results.
- Cache-generation checks prevent an old connection's request from refilling a disconnected cache. Switching connections clears the prior cache. Cache files contain no credential and are excluded from device backups.

Not implemented: GPS recording, Apple Watch companion, HealthKit, background upload/download scheduling, push, native sport-edit UI, local segment matching, offline write queue, pairing QR codes, App Store/TestFlight distribution, or Android. Garmin Connect sync is configured on the private backend. Importing from Files has transport coverage but still needs a real device/provider-file-picker exercise.

## Open and build

Open `Skrita.xcodeproj` in Xcode, select the **Skrita** scheme, and choose an iPhone simulator. The project is supplied; `project.yml` is its source of truth if regeneration is needed:

```sh
# From mobile/ios
xcodegen generate
xcodebuild -project Skrita.xcodeproj -scheme Skrita \
  -destination 'generic/platform=iOS Simulator' \
  -derivedDataPath DerivedData CODE_SIGN_IDENTITY=- build
```

Deployment target is iOS 17. The local build uses Xcode 27.2 / Swift 6.4.2 and Swift language mode 5. Simulator builds use local ad-hoc signing (`CODE_SIGN_IDENTITY=-`) so Keychain works; do not disable code signing for runtime tests. This does not require an Apple account. No third-party Swift dependencies are needed. `SkritaCore` is a local Swift package. A physical-device build requires selecting the user's development team/signing identity in Xcode; pass the existing team locally; never commit signing identifiers.

## Simulator backend

From the repository root, run the existing synthetic library:

```sh
.venv/bin/skrita --data-dir data/demo serve --port 8765
```

In simulator Settings, connect to `http://127.0.0.1:8765` with a blank token. A simulator's localhost reaches the development Mac; a physical iPhone's localhost does not.

The app starts in a clearly labeled fictional demo until connected. It restores the configured connection and cached snapshot on subsequent launches. Disconnect removes the phone cache and saved credential, without modifying server originals. No background execution entitlement is requested; refresh runs in the foreground.

## Physical-phone connection boundary

The current desktop library defaults to loopback. Do not enter a Mac LAN address and expect it to work automatically. A physical-phone path needs an authenticated HTTPS endpoint the phone can reach, with a certificate trusted by iOS. The owner’s phone uses authenticated HTTPS over a private Tailscale network.

The backend now supports a private access token and either direct TLS with explicit allowed hosts or a separately configured TLS reverse proxy to loopback. See the [mobile architecture and connection plan](../../docs/MOBILE.md).

## Tests

```sh
# Core contract, endpoint policy, transport, cache and recovery tests
swift test

# Include the live Python-to-Swift contract test (requires synthetic server above)
SKRITA_TEST_URL=http://127.0.0.1:8765 swift test

# UI navigation, simulator API connection, and app relaunch
# Use the ID of your own simulator: xcrun simctl list devices
xcodebuild -project Skrita.xcodeproj -scheme Skrita \
  -destination 'platform=iOS Simulator,id=<simulator-id>' \
  -derivedDataPath DerivedData CODE_SIGN_IDENTITY=- test
```

The UI suite expects the synthetic three-activity server on port 8765; to target another isolated synthetic server, prefix the command with `TEST_RUNNER_SKRITA_UITEST_URL=http://127.0.0.1:<port>`. A server without `activity_search` exercises the saved-summary fallback. It does not connect to Garmin. Tests use debug launch arguments to select the demo or simulator backend; these hooks are excluded from release builds.

Regenerate the deterministic demo library and contract fixtures after API changes, from the repository root:

```sh
.venv/bin/python scripts/export_mobile_fixture.py
```

Do not replace the fixture with personal recordings or production API output. Test results and remaining gaps are recorded in [PROGRESS.md](../../docs/handoff/PROGRESS.md) and [docs/VALIDATION.md](../../docs/VALIDATION.md).

## Ownership map

- `Sources/SkritaCore/Models.swift`: wire DTOs, cache envelope, date parsing, demo loader.
- `Sources/SkritaCore/APIClient.swift`: endpoint/transport/authentication/version policies and API calls.
- `Sources/SkritaCore/SnapshotStore.swift`: actor-isolated cache, connection fencing, repository.
- `App/KeychainStore.swift`: credential persistence.
- `App/LibraryModel.swift`: foreground app state and connection lifecycle.
- `App/RootView.swift`: replaceable SwiftUI inspection screens.
- `App/ActivitiesView.swift`, `App/ActivityCard.swift`: Activities search/filters, infinite scroll and cards (map preview, current-library PR trophy).
- `Sources/SkritaCore/DemoServer.swift`: bundled answers for the demo's read-only screens.
- `Sources/SkritaCore/ActivitySearch.swift`: search query/page DTOs and the saved-summary filter used offline, in the demo and with older servers.
- `Tests/SkritaCoreTests/`: deterministic native tests and optional live contract test.
- `UITests/`: simulator UI/integration tests.
- `AppTests/`: real simulator Keychain create/read/rotate/delete checks.
- `project.yml`: XcodeGen source; generated `.xcodeproj` is checked-in-ready.

## Intermittent UI-test taps

Sometimes one synthesized tap does nothing and a UI test fails at that step. In the five failures examined on 2026-12-15, the simulator's own log showed that `backboardd` had lost track of exactly that touch; the app received it as cancelled. This is a simulator fault, so do not add retries to the tests.

- After `simctl boot` and `simctl bootstatus`, wait until CoreSimulator's CPU use is low before starting `xcodebuild`. This makes the fault less likely, not impossible.
- To check a failure, run `xcrun xcresulttool export diagnostics` and search `system.logarchive` for `didn't see a previous touch down` at the time of the dead tap. Anything else is a real failure.
- A run that fails partway leaves a photo in the synthetic library; seed a new one.

## Garmin and segment UI fixture

From the repository root, choose an unused library directory. This creates three fictional rides, a saved segment, scanned suggestions, device statistics and daily readings with deliberate gaps. Pass the simulator's local date for the chart window.

```sh
.venv/bin/python scripts/seed_garmin_demo.py data/garmin-ui --end "$(date +%F)"
.venv/bin/skrita --data-dir data/garmin-ui serve --no-garmin --port 8794
```

In a separate terminal under `mobile/ios`, use the same port with the commands above. Set `SKRITA_TEST_URL=http://127.0.0.1:8794` for Swift tests. For the simulator, prefix xcodebuild with `TEST_RUNNER_SKRITA_UITEST_URL=http://127.0.0.1:8794 TEST_RUNNER_SKRITA_GARMIN_DEMO=1`. This enables `testSimulatorGarminAndCompactFeed`. The segment results test also needs a scanned library when run alone. Never aim the UI suite at a personal library.

For `testSimulatorBackcountryTour`, generate a separate fixture with `--tour`, serve it on its own port with `--no-garmin`, and set `TEST_RUNNER_SKRITA_TOUR_DEMO=1` and the matching `TEST_RUNNER_SKRITA_UITEST_URL`. Run that test alone. Its extra ski day changes the counts expected in the standard suite.
