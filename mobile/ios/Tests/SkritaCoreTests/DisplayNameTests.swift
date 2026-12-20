import Foundation
import XCTest
@testable import SkritaCore

private actor NameTransport: HTTPTransport {
    private var requests: [URLRequest] = []
    private var status = 200
    func setStatus(_ value: Int) { status = value }
    func recorded() -> [URLRequest] { requests }
    func send(_ request: URLRequest) async throws -> (Data, HTTPURLResponse) {
        requests.append(request)
        let json = #"{"id":"01234567-89ab-cdef-0123-456789abcdef","revision":4,"source":{"name":"Morning","sport":"running"},"overrides":{"name":null,"sport":null},"effective":{"name":"Morning","sport":"running"}}"#
        return (Data(json.utf8), HTTPURLResponse(url: request.url!, statusCode: status, httpVersion: nil, headerFields: nil)!)
    }
}

final class DisplayNameTests: XCTestCase {
    func testAutomaticTitleTracksExplicitEditsAndRestoration() throws {
        let data = #"{"id":"tour","name":"alpine_skiing activity","sport":"alpine_skiing","display_sport":"backcountry_skiing","automatic_title":"Backcountry Skiing","name_overridden":false}"#
        let tour = try APIJSON.decoder().decode(ActivitySummary.self, from: Data(data.utf8))
        XCTAssertEqual(tour.presentationName, "Backcountry Skiing")
        XCTAssertEqual(tour.sport, "alpine_skiing")
        XCTAssertTrue(ActivitySearchQuery(keyword: "backcountry skiing").matches(tour))
        XCTAssertFalse(ActivitySearchQuery(keyword: "alpine").matches(tour))
        XCTAssertEqual(tour.displaying(tour.name).presentationName, "alpine_skiing activity")
        let named = tour.displaying("Ridge tour")
        XCTAssertEqual(named.presentationName, "Ridge tour")
        XCTAssertFalse(ActivitySearchQuery(keyword: "backcountry").matches(named))
        XCTAssertEqual(named.displaying(tour.name, custom: false).presentationName, "Backcountry Skiing")
    }

    func testSavedNameFollowsRecordLabelsAndOfflineSearch() async throws {
        let original = try APIJSON.demo()
        let record = try XCTUnwrap(original.library.records.first)
        let changed = original.displaying("Wildflower loop", for: record.activityId)
        let folder = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: folder) }
        let cache = SnapshotStore(file: folder.appendingPathComponent("snapshot"))
        try await cache.save(changed, ticket: cache.ticket())
        let saved = try await cache.load(endpoint: original.endpoint)
        let loaded = try XCTUnwrap(saved)
        XCTAssertEqual(loaded.savedAt, original.savedAt)
        XCTAssertEqual(loaded.truncated, original.truncated)
        XCTAssertEqual(loaded.library.records.map(\.value), original.library.records.map(\.value))
        XCTAssertEqual(loaded.library.records.map(\.id), original.library.records.map(\.id))
        for (new, old) in zip(loaded.library.records, original.library.records) {
            XCTAssertEqual(new.name, old.activityId == record.activityId ? "Wildflower loop" : old.name)
        }
        let results = LocalActivitySearch.page(loaded.library.activities, query: .init(keyword: "wildflower"))
        XCTAssertEqual(results.items.map(\.id), [record.activityId])
        XCTAssertNotEqual(original.library.records.first?.name, "Wildflower loop")
    }

    func testMetadataSaveClearAndConflict() async throws {
        let transport = NameTransport()
        let client = try APIClient(endpoint: "http://localhost:8765", token: "", allowSimulatorHTTP: true, transport: transport)
        let id = "01234567-89ab-cdef-0123-456789abcdef"
        let metadata = try await client.activityMetadata(id)
        XCTAssertEqual(metadata.revision, 4)
        XCTAssertEqual(metadata.source.name, "Morning")
        try await client.setActivityName(id, name: "Trail day", revision: 4)
        try await client.setActivityName(id, name: nil, revision: 5)
        let requests = await transport.recorded()
        XCTAssertEqual(requests.map(\.httpMethod), ["GET", "PATCH", "PATCH"])
        XCTAssertEqual(requests[1].value(forHTTPHeaderField: "X-Skrita-Client"), "local")
        let first = try XCTUnwrap(JSONSerialization.jsonObject(with: XCTUnwrap(requests[1].httpBody)) as? [String: Any])
        XCTAssertEqual(first["name"] as? String, "Trail day")
        XCTAssertEqual(first["expected_revision"] as? Int, 4)
        let second = try XCTUnwrap(JSONSerialization.jsonObject(with: XCTUnwrap(requests[2].httpBody)) as? [String: Any])
        XCTAssertTrue(second["name"] is NSNull)
        XCTAssertEqual(second["expected_revision"] as? Int, 5)
        await transport.setStatus(409)
        do {
            try await client.setActivityName(id, name: "Conflicting", revision: 4)
            XCTFail("Expected a conflict")
        } catch let error as APIError {
            XCTAssertEqual(error, .http(409))
        }
    }
}
