import XCTest
@testable import SkritaCore

final class PaceTests: XCTestCase {
    private struct Contract: Decodable { let predictions: RacePredictions; let activity: ActivityPace }

    func testServerContract() throws {
        let url = try XCTUnwrap(Bundle.module.url(forResource: "pace-contract", withExtension: "json"))
        let contract = try APIJSON.decoder().decode(Contract.self, from: Data(contentsOf: url))
        XCTAssertEqual(contract.predictions.predictions.map(\.distanceM), [5000, 10000, 21097.5, 42195])
        XCTAssertNotNil(contract.predictions.predictions.first?.seconds)
        XCTAssertNil(contract.predictions.predictions.last?.seconds)  // one 6 km run cannot support a marathon
        XCTAssertEqual(contract.predictions.threshold?.isEstimate, true)
        XCTAssertEqual(contract.predictions.zones.count, 6)
        XCTAssertNil(contract.predictions.zones.first?.seconds)
        let result = try XCTUnwrap(contract.activity.result)
        XCTAssertEqual(result.zones.compactMap(\.seconds).reduce(0, +), 2000, accuracy: 1)
    }

    func testZoneRanges() {
        func zone(_ slow: Double?, _ fast: Double?) -> PaceZone { PaceZone(zone: 1, slowestSPerKm: slow, fastestSPerKm: fast, seconds: nil) }
        XCTAssertEqual(zone(360, 300).rangeText(.metric), "6:00–5:00 /km")
        XCTAssertEqual(zone(nil, 360).rangeText(.metric), "slower than 6:00 /km")
        XCTAssertEqual(zone(240, nil).rangeText(.imperial), "faster than 6:26 /mi")
    }

    func testOtherSportsHaveNoResult() throws {
        let pace = try APIJSON.decoder().decode(ActivityPace.self, from: Data(#"{"state":"not_applicable","result":null}"#.utf8))
        XCTAssertNil(pace.result)
    }
}
