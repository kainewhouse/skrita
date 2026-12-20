import XCTest
@testable import SkritaCore

final class SegmentResultsTests: XCTestCase {
    func testPlotKeepsGapsAndNormalizesDistance() throws {
        let json = """
        {"id":"e","points":[
        {"distance_m":0,"elapsed_s":0,"latitude":40,"longitude":-105,"power_w":0},
        {"distance_m":107,"elapsed_s":10,"latitude":40,"longitude":-105},
        {"distance_m":215,"elapsed_s":20,"latitude":40,"longitude":-105,"power_w":210}]}
        """
        let profile = try APIJSON.decoder().decode(SegmentEffortAnalysis.self, from: Data(json.utf8))
        let points = profile.plot(length: 200, units: .metric) { $0.powerW }
        XCTAssertEqual(points.map(\.distance), [0, 0.2])
        XCTAssertEqual(points.map(\.block), [0, 1])
        XCTAssertEqual(points.map(\.value), [0, 210])
    }

    func testLiveSegmentHistoryAndProfiles() async throws {
        guard let url = ProcessInfo.processInfo.environment["SKRITA_TEST_URL"] else { throw XCTSkip("No synthetic server") }
        let client = try APIClient(endpoint: url, token: "", allowSimulatorHTTP: true)
        let snapshot = try await client.fetchSnapshot()
        let id = try XCTUnwrap(snapshot.library.segments.first?.id)
        let history = try await client.segmentResults(id, suggested: false)
        let first = try XCTUnwrap(history.efforts.first)
        XCTAssertEqual(first.rank, 1)
        XCTAssertNotNil(first.date)
        let context = try await client.activityContext(first.activityId)
        XCTAssertTrue(context.segmentEfforts.contains { $0.id == first.id })
        let profile = try await client.segmentAnalysis(id, effort: first.id, suggested: false)
        XCTAssertEqual(profile.id, first.id)
        XCTAssertEqual(try XCTUnwrap(profile.points.last?.elapsedS), first.elapsedS, accuracy: 0.001)
        if let hit = context.suggestedSegments?.first {
            let preview = try await client.segmentResults(hit.segmentId, suggested: true)
            XCTAssertTrue(preview.efforts.contains { $0.id == hit.id })
        }
    }
}
