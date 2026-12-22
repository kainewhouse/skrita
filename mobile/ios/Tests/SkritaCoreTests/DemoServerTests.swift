import XCTest
@testable import SkritaCore

/// Every request a demo screen makes must have a bundled answer.
final class DemoServerTests: XCTestCase {
    private let zone = "America/Denver"
    private let end = APIJSON.demoToday

    func testTrendScreensAnswerEveryRangeTheyOffer() async throws {
        let client = try APIClient.demo()
        for span in ["28d", "1mo", "3mo", "1yr", "3yr", "all"] {
            let trends = try await client.garminTrends(end: end, span: span)
            XCTAssertTrue(trends.metrics.values.contains { $0.count > 0 }, span)
        }
        let whole = try await client.trainingSeries(start: nil, end: end)
        XCTAssertEqual(whole.days.first?.date, "2025-04-15")
        XCTAssertEqual(whole.days.last?.date, end)
        let month = try await client.trainingSeries(start: "2026-03-16", end: end, sport: "running")
        XCTAssertEqual(month.days.count, 31)
        // The day before each range's end, one, three, twelve and thirty-six months earlier.
        for start in [nil, "2026-03-19", "2026-03-16", "2026-01-16", "2025-04-16", "2023-04-16"] {
            let curve = try await client.powerCurve(sport: nil, start: start, end: end, timezone: zone)
            XCTAssertFalse(curve.points.isEmpty, start ?? "all")
        }
        let ftp = try await client.ftpHistory(sport: "cycling", timezone: zone)
        XCTAssertEqual(ftp.configured.count, 2)
        let pace = try await client.racePredictions(timezone: zone)
        XCTAssertFalse(pace.predictions.isEmpty)
        _ = try await client.garminCoverage()
    }

    func testCalendarCoversBothYears() async throws {
        let client = try APIClient.demo()
        var total = 0
        for year in 2025...2026 {
            let calendar = try await client.trainingCalendar(year: year, timezone: zone, sport: nil)
            total += calendar.totals.count
            for month in 1...12 {
                let log = try await client.trainingLog(year: year, month: month, timezone: zone, sport: nil)
                XCTAssertEqual(log.totals.count, calendar.months[month - 1].totals.count)
            }
        }
        XCTAssertEqual(total, try APIJSON.demo().library.activities.count)
    }

    func testRoutesAndSegmentsOpenTheirHistory() async throws {
        let client = try APIClient.demo()
        let library = try APIJSON.demo().library
        let known = Set(library.activities.map(\.id))
        let found = try await client.discovery()
        XCTAssertFalse(found.stale)
        XCTAssertFalse(found.routes.isEmpty)
        XCTAssertFalse(found.suggestions.isEmpty)
        for (id, suggested) in library.segments.map({ ($0.id, false) }) + found.suggestions.map({ ($0.id, true) }) {
            let results = try await client.segmentResults(id, suggested: suggested)
            XCTAssertGreaterThan(results.efforts.count, 2)
            for effort in results.efforts {
                XCTAssertTrue(known.contains(effort.activityId))
                let analysis = try await client.segmentAnalysis(id, effort: effort.id, suggested: suggested)
                XCTAssertGreaterThan(analysis.points.count, 5)
            }
        }
    }

    func testBundleShowsActivityFeaturesAndAnAnniversary() throws {
        let library = try APIJSON.demo().library
        let bundles = try library.activities.map { try APIJSON.demoActivity($0.id) }
        XCTAssertTrue(bundles.allSatisfy { $0.charts?.points.isEmpty == false && $0.detail.garmin != nil })
        XCTAssertTrue(bundles.contains { $0.detail.terrain != nil })
        XCTAssertTrue(bundles.contains { $0.pace?.result?.zones.isEmpty == false })
        XCTAssertTrue(bundles.contains { ($0.lapStats?.laps.count ?? 0) > 3 })
        let today = try XCTUnwrap(APIJSON.day(end, timeZone: XCTUnwrap(TimeZone(identifier: zone))))
        let memory = OnThisDay.pick(from: library.activities, now: today, zone: try XCTUnwrap(TimeZone(identifier: zone)),
                                    lastShown: nil, dismissed: nil)
        XCTAssertEqual(memory?.years, 1)
    }

    func testDemoRefusesWritesAndUnknownReads() async throws {
        let client = try APIClient.demo()
        do { try await client.requestGarminSync(); XCTFail("The demo must not accept writes") }
        catch let error as APIError { XCTAssertEqual(error, .http(404)) }
        do { _ = try await client.activityDetail("missing"); XCTFail("Expected no answer") }
        catch let error as APIError { XCTAssertEqual(error, .http(404)) }
    }
}
