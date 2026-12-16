import XCTest
@testable import SkritaCore

final class UnitsTests: XCTestCase {
    func testImperialIsTheDefaultAndTheChoiceIsRemembered() throws {
        let name = "UnitsTests-\(UUID().uuidString)"
        let defaults = try XCTUnwrap(UserDefaults(suiteName: name))
        defer { defaults.removePersistentDomain(forName: name) }
        XCTAssertEqual(UnitSystem.saved(in: defaults), .imperial)
        defaults.set("metric", forKey: UnitSystem.defaultsKey)
        XCTAssertEqual(UnitSystem.saved(in: defaults), .metric)
        defaults.set("cubits", forKey: UnitSystem.defaultsKey)
        XCTAssertEqual(UnitSystem.saved(in: defaults), .imperial)
    }

    func testFormatsBothSystems() {
        XCTAssertEqual(UnitSystem.imperial.distanceText(16093.44), "10.00 mi")
        XCTAssertEqual(UnitSystem.metric.distanceText(16093.44), "16.09 km")
        XCTAssertEqual(UnitSystem.imperial.elevationText(304.8), "1000 ft")
        XCTAssertEqual(UnitSystem.metric.elevationText(304.8), "305 m")
        XCTAssertEqual(UnitSystem.imperial.speedText(10), "22 mph")
        XCTAssertEqual(UnitSystem.metric.speedText(10), "36 km/h")
        XCTAssertEqual(UnitSystem.imperial.paceText(300), "8:03 /mi")
        XCTAssertEqual(UnitSystem.metric.paceText(300), "5:00 /km")
    }

    func testMissingValuesAreNeverZero() {
        for units in UnitSystem.allCases {
            XCTAssertEqual(units.distanceText(nil), "Unknown")
            XCTAssertEqual(units.elevationText(nil), "Unknown")
            XCTAssertEqual(units.speedText(.nan), "Unknown")
            XCTAssertEqual(units.paceText(nil), "—")
            XCTAssertEqual(units.paceText(0), "—")
            XCTAssertEqual(units.distanceText(0), units == .imperial ? "0.00 mi" : "0.00 km")
        }
    }

    func testEffortTargetsKeepTheirNames() {
        for units in UnitSystem.allCases {
            XCTAssertEqual([400, 1000, 1609.344, 5000, 10000, 21097.5, 42195].map(units.targetText),
                           ["400 m", "1 km", "1 mi", "5 km", "10 km", "Half marathon", "Marathon"])
        }
        XCTAssertEqual(UnitSystem.imperial.targetText(2500), "1.55 mi")
    }
}
