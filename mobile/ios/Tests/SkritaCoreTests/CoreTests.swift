import Foundation
import XCTest
@testable import SkritaCore

private actor FixtureTransport: HTTPTransport {
    let fixture: LibrarySnapshot
    var failure: Int?
    var requests: [URLRequest] = []
    init() throws { fixture = try APIJSON.demo() }
    func setFailure(_ code: Int?) { failure = code }
    func seenRequests() -> [URLRequest] { requests }

    func send(_ request: URLRequest) async throws -> (Data, HTTPURLResponse) {
        requests.append(request)
        let encoder = JSONEncoder()
        encoder.keyEncodingStrategy = .convertToSnakeCase
        let data: Data
        switch request.url!.path {
        case "/api/capabilities":
            data = try encoder.encode(Capabilities(apiVersion: 1, libraryId: "test-library", authenticationRequired: true, features: [], garminSync: false, exportFormats: nil))
        case "/api/activities": data = try encoder.encode(fixture.library.activities)
        case "/api/records": data = try encoder.encode(fixture.library.records)
        case "/api/segments": data = try encoder.encode(fixture.library.segments)
        case "/api/status": data = try encoder.encode(fixture.library.status)
        default: data = Data("{}".utf8)
        }
        let code = failure ?? (request.httpMethod == "POST" ? 202 : 200)
        return (data, HTTPURLResponse(url: request.url!, statusCode: code, httpVersion: nil, headerFields: nil)!)
    }
}

final class CoreTests: XCTestCase {
    func testBackendContractFixtureAndSIValues() throws {
        let snapshot = try APIJSON.demo()
        XCTAssertEqual(snapshot.library.activities.count, 3)
        XCTAssertEqual(snapshot.library.segments.count, 1)
        XCTAssertTrue(snapshot.library.capabilities.garminSync)
        let activity = try XCTUnwrap(snapshot.library.activities.first)
        XCTAssertNotNil(activity.startDate)
        XCTAssertGreaterThan(try XCTUnwrap(activity.analysis?.metrics["distance_m"]?.value), 3000)
        XCTAssertFalse(snapshot.library.records.isEmpty)
        XCTAssertEqual(snapshot.library.training?.days.count, 46)
        XCTAssertGreaterThan(try XCTUnwrap(snapshot.library.training?.days.first?.load), 0)
        XCTAssertNotNil(APIJSON.date("2026-01-01T12:00:00.123456+00:00"))
        XCTAssertNotNil(APIJSON.date("2026-01-01T12:00:00Z"))
    }

    func testActivityDetailFixtureAndAlignedCharts() throws {
        let snapshot = try APIJSON.demo()
        let summary = try XCTUnwrap(snapshot.library.activities.first)
        XCTAssertNil(summary.analysis?.splits)
        let bundle = try APIJSON.demoActivity(summary.id)
        XCTAssertEqual(bundle.detail.analysis?.version, "1.3.0")
        XCTAssertGreaterThan(try XCTUnwrap(bundle.detail.analysis?.splits?["km"]?.count), 1)
        let charts = try XCTUnwrap(bundle.charts)
        XCTAssertLessThanOrEqual(charts.points.count, 2000)
        XCTAssertEqual(charts.points.first?.sampleIndex, 0)
        XCTAssertEqual(charts.points.last?.sampleIndex, charts.totalSamples - 1)
        XCTAssertGreaterThan(try XCTUnwrap(bundle.training?.result?.load), 0)
        XCTAssertEqual(bundle.training?.result?.zoneSeconds.count, 5)
        let context = try XCTUnwrap(bundle.context)
        XCTAssertEqual(context.activityId, summary.id)
        XCTAssertFalse(context.bestEfforts.isEmpty)
        XCTAssertFalse(context.segmentEfforts.isEmpty)
        XCTAssertEqual(context.segmentEfforts.first?.segmentId, snapshot.library.segments.first?.id)
        let route = try XCTUnwrap(context.route)
        XCTAssertEqual(route.activityCount, 3)
        XCTAssertEqual(route.activities.count, 3)
        XCTAssertNotNil(route.activities.first?.analysis?.version)
        XCTAssertNil(route.activities.first?.analysis?.splits)
    }

    func testContextDecodingAndLegacyBundle() throws {
        let json = """
        {"activity_id":"a","best_efforts":[{"id":"b","kind":"distance","target":1000,"value":300,"start":"2026-01-01T00:00:00Z","end":"2026-01-01T00:05:00Z","eligible":1,"excluded":0,"method":"test","analysis_version":"1","rank":1,"ranked_count":2}],"best_effort_total":1,"segment_efforts":[{"id":"s","segment_id":"seg","segment_name":"Hill","segment_version":1,"elapsed_s":60,"distance_m":300,"start":"2026-01-01T00:00:00Z","end":"2026-01-01T00:01:00Z","uncertainty_s":2,"eligible":0,"excluded":1,"rank":null,"ranked_count":0}],"segment_effort_total":1,"route":null}
        """
        let context = try APIJSON.decoder().decode(ActivityContext.self, from: Data(json.utf8))
        XCTAssertEqual(context.bestEfforts.first?.rank, 1)
        XCTAssertEqual(context.segmentEfforts.first?.excluded, 1)
        XCTAssertNil(context.segmentEfforts.first?.rank)
        let summary = try XCTUnwrap(APIJSON.demo().library.activities.first)
        // Existing bundles without context must remain decodable.
        let bundle = try APIJSON.demoActivity(summary.id)
        let encoder = JSONEncoder()
        encoder.keyEncodingStrategy = .convertToSnakeCase
        var legacy = try XCTUnwrap(JSONSerialization.jsonObject(with: encoder.encode(bundle)) as? [String: Any])
        legacy.removeValue(forKey: "context")
        legacy.removeValue(forKey: "lap_stats")
        let decoded = try APIJSON.decoder().decode(ActivityBundle.self, from: JSONSerialization.data(withJSONObject: legacy))
        XCTAssertEqual(decoded.detail.id, summary.id)
        XCTAssertNil(decoded.context)
        XCTAssertNil(decoded.lapStats)
    }

    func testPreviewContractDecoding() throws {
        let json = """
        {"activity_id":"demo","preview_version":"1.0.0","stream_hash":"hash","metadata_revision":2,"total_samples":1200,"points":[{"sample_index":0,"block":0,"latitude":40.0,"longitude":-105.0},{"sample_index":1199,"block":1,"latitude":40.1,"longitude":-105.1}],"truncated":true}
        """
        let preview = try APIJSON.decoder().decode(ActivityPreview.self, from: Data(json.utf8))
        XCTAssertEqual(preview.activityId, "demo")
        XCTAssertEqual(preview.points.map(\.block), [0, 1])
        XCTAssertTrue(preview.truncated)
    }

    func testLapContractFromSyntheticFIT() throws {
        let url = try XCTUnwrap(Bundle.module.url(forResource: "lap-contract", withExtension: "json"))
        let result = try APIJSON.decoder().decode(ActivityLapStats.self, from: Data(contentsOf: url))
        XCTAssertEqual(result.version, "1.0.0")
        XCTAssertEqual(result.analysisVersion, "1.3.0")
        XCTAssertEqual(result.laps.map(\.ordinal), [1, 2])
        for lap in result.laps {
            XCTAssertEqual(lap.source.distanceM, 50)
            XCTAssertEqual(lap.metrics["moving_time_s"]?.value, 10)
            XCTAssertEqual(lap.metrics["average_heart_rate_bpm"]?.value, 140)
            XCTAssertEqual(lap.metrics["average_power_w"]?.value, 0)
            XCTAssertEqual(lap.metrics["average_gap_pace_s_per_km"]?.value, 200)
        }
    }

    func testPreviewRejectsInvalidBounds() async throws {
        let transport = try FixtureTransport()
        let client = try APIClient(endpoint: "https://library.example", token: String(repeating: "t", count: 43), transport: transport)
        for limit in [1, 513] {
            do { _ = try await client.activityPreview("demo", maxPoints: limit); XCTFail("Expected invalid limit") }
            catch let error as APIError { XCTAssertEqual(error, .invalidResponse) }
        }
        let requests = await transport.seenRequests()
        XCTAssertTrue(requests.isEmpty)
    }

    func testTrackThinningAndExportFilename() {
        let thinned = APIClient.thin(Array(0..<10_001), to: 2000)
        XCTAssertEqual(thinned.count, 2000)
        XCTAssertEqual(thinned.first, 0)
        XCTAssertEqual(thinned.last, 10_000)
        XCTAssertEqual(APIClient.thin([1, 2, 3], to: 2000), [1, 2, 3])
        XCTAssertEqual(APIClient.filename(fromDisposition: "attachment; filename=\"Morning-Run-2026-12-06.gpx\""), "Morning-Run-2026-12-06.gpx")
        XCTAssertEqual(APIClient.filename(fromDisposition: "attachment; filename=\"../../etc/passwd\""), "passwd")
        XCTAssertNil(APIClient.filename(fromDisposition: "attachment"))
    }

    func testEndpointPolicy() throws {
        let token = String(repeating: "a", count: 43)
        XCTAssertThrowsError(try APIClient(endpoint: "http://192.168.1.2:8765", token: token, allowSimulatorHTTP: true))
        XCTAssertThrowsError(try APIClient(endpoint: "http://127.0.0.1:8765", token: token))
        XCTAssertThrowsError(try APIClient(endpoint: "https://user:secret@example.com", token: token))
        XCTAssertThrowsError(try APIClient(endpoint: "https://example.com?token=secret", token: token))
        XCTAssertThrowsError(try APIClient(endpoint: "https://example.com/api", token: token))
        XCTAssertThrowsError(try APIClient(endpoint: "https://example.com", token: ""))
        XCTAssertThrowsError(try APIClient(endpoint: "https://example.com", token: token + "\r\n"))
        XCTAssertNoThrow(try APIClient(endpoint: "https://example.com", token: token))
        XCTAssertNoThrow(try APIClient(endpoint: "http://127.0.0.1:8765", token: "", allowSimulatorHTTP: true))
    }

    func testRefreshAuthorizationAndSafeUpload() async throws {
        let transport = try FixtureTransport()
        let token = String(repeating: "t", count: 43)
        let client = try APIClient(endpoint: "https://library.example", token: token, transport: transport)
        let snapshot = try await client.fetchSnapshot()
        XCTAssertEqual(snapshot.library.capabilities.libraryId, "test-library")
        XCTAssertEqual(snapshot.library.activities.count, 3)
        let refreshRequests = await transport.seenRequests()
        XCTAssertFalse(refreshRequests.contains { $0.url?.path.hasSuffix("/context") == true })
        try await client.upload(Data("fictional".utf8), filename: "ride & morning.fit")
        let requests = await transport.seenRequests()
        XCTAssertTrue(requests.allSatisfy { $0.value(forHTTPHeaderField: "Authorization") == "Bearer " + token })
        let upload = try XCTUnwrap(requests.last)
        XCTAssertEqual(upload.httpMethod, "POST")
        XCTAssertEqual(upload.value(forHTTPHeaderField: "X-Skrita-Client"), "local")
        XCTAssertEqual(URLComponents(url: upload.url!, resolvingAgainstBaseURL: false)?.queryItems?.first?.value, "ride & morning.fit")
        await transport.setFailure(401)
        do { _ = try await client.fetchSnapshot(); XCTFail("Expected authorization error") }
        catch let error as APIError { XCTAssertEqual(error, .unauthorized) }
    }

    func testCacheRoundTripEndpointIsolationAndDisconnectFence() async throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: root) }
        let cache = SnapshotStore(file: root.appendingPathComponent("cache.json"))
        let snapshot = try APIJSON.demo()
        let ticket = await cache.ticket()
        try await cache.save(snapshot, ticket: ticket)
        let loaded = try await cache.load(endpoint: "demo")
        XCTAssertEqual(loaded?.library.activities.count, 3)
        let other = try await cache.load(endpoint: "https://different.example")
        XCTAssertNil(other)
        try await cache.clear()
        do { try await cache.save(snapshot, ticket: ticket); XCTFail("Old request must not repopulate cleared cache") }
        catch let error as APIError { XCTAssertEqual(error, .cancelled) }
        let cleared = try await cache.load(endpoint: "demo")
        XCTAssertNil(cleared)
    }

    func testFailedRefreshPreservesLastCompleteSnapshot() async throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: root) }
        let transport = try FixtureTransport()
        let client = try APIClient(endpoint: "https://library.example", token: String(repeating: "t", count: 43), transport: transport)
        let cache = SnapshotStore(file: root.appendingPathComponent("cache.json"))
        let repository = LibraryRepository(client: client, cache: cache)
        let first = try await repository.refresh()
        await transport.setFailure(503)
        do { _ = try await repository.refresh(); XCTFail("Expected refresh failure") }
        catch let error as APIError { XCTAssertEqual(error, .http(503)) }
        let saved = try await repository.cached()
        XCTAssertEqual(saved?.savedAt, first.savedAt)
        XCTAssertEqual(saved?.library.activities.count, 3)
    }

    func testOptionalLiveBackendContract() async throws {
        guard let endpoint = ProcessInfo.processInfo.environment["SKRITA_TEST_URL"] else {
            throw XCTSkip("Set SKRITA_TEST_URL to an isolated synthetic backend for the live contract test")
        }
        let client = try APIClient(endpoint: endpoint, token: "", allowSimulatorHTTP: true)
        let snapshot = try await client.fetchSnapshot()
        XCTAssertEqual(snapshot.library.capabilities.apiVersion, 1)
        XCTAssertEqual(snapshot.library.activities.count, 3)
        XCTAssertTrue(snapshot.library.capabilities.garminSync)
        XCTAssertNotNil(snapshot.library.training)
        let activity = try XCTUnwrap(snapshot.library.activities.first)
        let detail = try await client.activityDetail(activity.id)
        XCTAssertNotNil(detail.analysis?.splits?["km"])
        let charts = try await client.activityCharts(activity.id, maxPoints: 50)
        XCTAssertLessThanOrEqual(charts.points.count, 50)
        XCTAssertEqual(charts.analysisVersion, "1.3.0")
        let preview = try await client.activityPreview(activity.id, maxPoints: 10)
        XCTAssertEqual(preview.activityId, activity.id)
        XCTAssertLessThanOrEqual(preview.points.count, 10)
        XCTAssertEqual(preview.points.first?.sampleIndex, 0)
        XCTAssertEqual(preview.points.last?.sampleIndex, preview.totalSamples - 1)
        let lapStats = try await client.activityLapStats(activity.id)
        XCTAssertEqual(lapStats.activityId, activity.id)
        XCTAssertEqual(lapStats.version, "1.0.0")
        let training = try await client.activityTraining(activity.id)
        XCTAssertNotNil(training.result)
        XCTAssertTrue(snapshot.library.capabilities.features.contains("activity_context"))
        let context = try await client.activityContext(activity.id, limit: 1)
        XCTAssertEqual(context.activityId, activity.id)
        XCTAssertEqual(context.bestEfforts.count, 1)
        XCTAssertEqual(context.route?.activities.count, 3)
        XCTAssertNotNil(context.route?.activities.first?.analysis?.version)
        let segment = try XCTUnwrap(snapshot.library.segments.first)
        let efforts = try await client.segmentEfforts(segment.id)
        XCTAssertEqual(efforts.count, 3)
    }
}
