# Skrita for iPhone

Native iPhone foundation, selected by the user on December 6, 2026. SwiftUI screens are deliberately provisional. Shared activity processing remains in the Python backend; the phone does not implement a second set of statistics or matchers.

## Current scope

- Typed API models, capability/version handshake, stable server library identity.
- Activities with keyword/sport/date search and progressive server pages (capability `activity_search`), their available metrics/quality flags, personal records, segment list and connected effort history, processing/sync status, and a provisional Training chart backed by the server's versioned daily series.
- Activity photo picker, metadata-free previews, map/photo carousel and cover ordering (capability `activity_photos`); photo bytes stay in memory. Physical picker/upload verification remains pending.
- Fictional bundled demo generated from the real backend API.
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

Deployment target is iOS 17. The local build uses Xcode 26.6 / Swift 6.3.3 and Swift language mode 5. Simulator builds use local ad-hoc signing (`CODE_SIGN_IDENTITY=-`) so Keychain works; do not disable code signing for runtime tests. This does not require an Apple account. No third-party Swift dependencies are needed. `SkritaCore` is a local Swift package. A physical-device build requires selecting the user's development team/signing identity in Xcode; pass the existing team locally; never commit signing identifiers.

## Simulator backend

From the repository root, run the existing synthetic library:

```sh
.venv/bin/skrita --data-dir data/demo serve --port 8765
```

In simulator Settings, connect to `http://127.0.0.1:8765` with a blank token. A simulator's localhost reaches the development Mac; a physical iPhone's localhost does not.

The app starts in a clearly labeled fictional demo until connected. It restores the configured connection and cached snapshot on subsequent launches. Disconnect removes the phone cache and saved credential, without modifying server originals. No background execution entitlement is requested; refresh runs in the foreground.

## Physical-phone connection boundary

The current desktop library defaults to loopback. Do not enter a Mac LAN address and expect it to work automatically. A physical-phone path needs an authenticated HTTPS endpoint the phone can reach, with a certificate trusted by iOS. The owner’s existing installation uses authenticated tailnet HTTPS; physical connection review remains pending for the latest app build.

The backend now supports a private access token and either direct TLS with explicit allowed hosts or a separately configured TLS reverse proxy to loopback. See the [mobile architecture and connection plan](../../docs/MOBILE.md). Physical-device verification of the latest build remains an integration milestone.

## Tests

```sh
# Core contract, endpoint policy, transport, cache and recovery tests
swift test

# Include the live Python-to-Swift contract test (requires synthetic server above)
SKRITA_TEST_URL=http://127.0.0.1:8765 swift test

# UI navigation, simulator API connection, and app relaunch
# Replace the destination UUID if using another dedicated simulator.
xcodebuild -project Skrita.xcodeproj -scheme Skrita \
  -destination 'platform=iOS Simulator,id=AFDE2B10-E5E9-46EA-92BF-3768CD89A96E' \
  -derivedDataPath DerivedData CODE_SIGN_IDENTITY=- test
```

The UI suite expects the synthetic three-activity server on port 8765; to target another isolated synthetic server, prefix the command with `TEST_RUNNER_SKRITA_UITEST_URL=http://127.0.0.1:<port>`. A server without `activity_search` exercises the saved-summary fallback. It does not connect to Garmin. Tests use debug launch arguments to select the demo or simulator backend; these hooks are excluded from release builds.

Regenerate the deterministic synthetic contract fixture after API changes, from the repository root:

```sh
.venv/bin/python scripts/export_mobile_fixture.py
```

Do not replace the fixture with personal recordings or production API output. Test results and remaining gaps are recorded in [PROGRESS.md](../../PROGRESS.md) and [docs/VALIDATION.md](../../docs/VALIDATION.md).

## Ownership map

- `Sources/SkritaCore/Models.swift`: wire DTOs, cache envelope, date parsing, demo loader.
- `Sources/SkritaCore/APIClient.swift`: endpoint/transport/authentication/version policies and API calls.
- `Sources/SkritaCore/SnapshotStore.swift`: actor-isolated cache, connection fencing, repository.
- `App/KeychainStore.swift`: credential persistence.
- `App/LibraryModel.swift`: foreground app state and connection lifecycle.
- `App/RootView.swift`: replaceable SwiftUI inspection screens.
- `App/ActivitiesView.swift`, `App/ActivityCard.swift`: Activities search/filters, infinite scroll and cards (map preview, current-library PR trophy).
- `Sources/SkritaCore/ActivitySearch.swift`: search query/page DTOs and the saved-summary filter used offline, in the demo and with older servers.
- `Tests/SkritaCoreTests/`: deterministic native tests and optional live contract test.
- `UITests/`: simulator UI/integration tests.
- `AppTests/`: real simulator Keychain create/read/rotate/delete checks.
- `project.yml`: XcodeGen source; generated `.xcodeproj` is checked-in-ready.
