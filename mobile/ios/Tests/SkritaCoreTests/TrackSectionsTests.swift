import XCTest
@testable import SkritaCore

final class TrackSectionsTests: XCTestCase {
    /// One point per entry: (elapsed seconds, latitude in 1e-4 degrees or nil, block).
    private func points(_ rows: [(Double?, Double?, Int)]) throws -> [ActivityChartPoint] {
        try rows.enumerated().map { index, row in
            var object: [String: Any] = ["sampleIndex": index, "block": row.2]
            if let time = row.0 { object["elapsedS"] = time }
            if let step = row.1 { object["latitude"] = 40 + step * 1e-4; object["longitude"] = -105.0 }
            return try JSONDecoder().decode(ActivityChartPoint.self, from: JSONSerialization.data(withJSONObject: object))
        }
    }

    func testSensorChangesDoNotBreakTheLine() throws {
        let track = try points([(0, 0, 1), (5, 1, 1), (10, 2, 2), (15, 3, 3), (20, 4, 3)])
        XCTAssertEqual(TrackSections.split(track).map(\.count), [5])
    }

    func testMissingPositionsAndRecordingGapsStillBreakTheLine() throws {
        let missing = try points([(0, 0, 1), (5, 1, 1), (10, nil, 2), (15, 3, 3), (20, 4, 3)])
        XCTAssertEqual(TrackSections.split(missing).map(\.count), [2, 2])
        let gap = try points([(0, 0, 1), (5, 1, 1), (305, 40, 2), (310, 41, 2)])
        XCTAssertEqual(TrackSections.split(gap).map(\.count), [2, 2])
    }

    func testPausesInPlaceAndThinnedRecordingsStayJoined() throws {
        let pause = try points([(0, 0, 1), (5, 1, 1), (305, 2, 2), (310, 3, 2)])
        XCTAssertEqual(TrackSections.split(pause).map(\.count), [4])
        let thinned = try points([(0, 0, 1), (40, 20, 1), (80, 40, 1), (120, 60, 1)])
        XCTAssertEqual(TrackSections.split(thinned).map(\.count), [4])
    }

    func testUntimedTracksFallBackToBlocks() throws {
        let track = try points([(nil, 0, 1), (nil, 1, 1), (nil, 2, 2), (nil, 3, 2)])
        XCTAssertEqual(TrackSections.split(track).map(\.count), [2, 2])
    }
}
