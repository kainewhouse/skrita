import XCTest
@testable import SkritaCore

final class PowerTests: XCTestCase {
    private struct Contract: Decodable { let curve: PowerCurve; let ftp: FtpHistory }

    func testDemoBundleCarriesPowerAnalysis() throws {
        let demo = try APIJSON.demo()
        let rides = demo.library.activities.filter { $0.sport == "cycling" }
        XCTAssertFalse(rides.isEmpty)
        for activity in rides {
            let power = try XCTUnwrap(try APIJSON.demoActivity(activity.id).power)
            XCTAssertEqual(power.state, "ready")
            let result = try XCTUnwrap(power.result)
            XCTAssertTrue(result.hasPower)
            let ftp = try XCTUnwrap(activity.start) < "2026-03-01" ? 205.0 : 220.0
            XCTAssertEqual(result.ftpW, ftp)
            XCTAssertEqual(result.zones.map(\.zone), Array(1...7))
            XCTAssertNil(result.zones.last?.upperW)
            XCTAssertEqual(result.intensity ?? 0, (result.weightedPowerW ?? 0) / ftp, accuracy: 1e-3)
            XCTAssertEqual(result.curve.map(\.durationS), result.curve.map(\.durationS).sorted())
        }
    }

    func testServerContractKeepsEstimatesApartFromConfiguredFtp() throws {
        let url = try XCTUnwrap(Bundle.module.url(forResource: "power-contract", withExtension: "json"))
        let contract = try APIJSON.decoder().decode(Contract.self, from: Data(contentsOf: url))
        XCTAssertEqual(contract.curve.sport, "cycling")
        XCTAssertEqual(contract.curve.group, "cycling")
        XCTAssertEqual(contract.curve.activityCount, 3)
        XCTAssertNotNil(contract.curve.points.first?.date)
        XCTAssertEqual(contract.ftp.configured.map(\.ftpW), [220])
        XCTAssertTrue(contract.ftp.estimates.isEmpty) // the ten-minute fictional rides are too short
    }

    func testRecordingWithoutPowerDecodesAsUnknown() throws {
        let json = #"{"state":"ready","result":{"curve":[],"zones":[],"warnings":["no_power_data"],"average_power_w":null,"load":null}}"#
        let power = try APIJSON.decoder().decode(ActivityPower.self, from: Data(json.utf8))
        XCTAssertEqual(power.result?.hasPower, false)
        XCTAssertNil(power.result?.load)
    }

    func testLiveSyntheticPowerWhenEnabled() async throws {
        guard let endpoint = ProcessInfo.processInfo.environment["SKRITA_TEST_URL"] else {
            throw XCTSkip("Set SKRITA_TEST_URL to an isolated synthetic backend")
        }
        let client = try APIClient(endpoint: endpoint, token: "", allowSimulatorHTTP: true)
        let curve = try await client.powerCurve(timezone: "America/Denver")
        XCTAssertEqual(curve.sport, "cycling")
        let id = try XCTUnwrap(curve.points.first?.activityId)
        let power = try await client.activityPower(id)
        XCTAssertNotNil(power.result?.weightedPowerW)
        let later = try await client.powerCurve(sport: "cycling", start: "2026-01-06", timezone: "America/Denver")
        XCTAssertTrue(later.points.isEmpty)
        let history = try await client.ftpHistory(sport: "running", timezone: "America/Denver")
        XCTAssertTrue(history.configured.isEmpty)
    }
}
