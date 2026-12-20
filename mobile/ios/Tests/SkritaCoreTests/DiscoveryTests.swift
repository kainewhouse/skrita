import XCTest
@testable import SkritaCore

final class DiscoveryTests: XCTestCase {
    func testDiscoveryResponseDecodesEvidenceAndOptionalFields() throws {
        let json = """
        {"activity_count":12,"scanned_count":12,"usable_count":9,"stale":false,"generated_at":null,
        "routes":[],"suggestions":[{"id":"one","sport":"running","kind":"climb","activity_id":"abc",
        "stream_hash":"hash","start_index":10,"end_index":50,"distance_m":400,"rise_m":30,
        "activity_ids":["abc","def"],"first_year":2023,"last_year":2025,
        "points":[{"latitude":40.0,"longitude":-105.0}]}]}
        """
        let result = try APIJSON.decoder().decode(DiscoveryResults.self, from: Data(json.utf8))
        XCTAssertEqual(result.usableCount, 9)
        let item = try XCTUnwrap(result.suggestions.first)
        XCTAssertEqual(item.title, "Repeated climb")
        XCTAssertEqual(item.startIndex, 10)
        XCTAssertEqual(item.activityIds.count, 2)
        XCTAssertEqual(item.points.first?.longitude, -105)
    }
}
