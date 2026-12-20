import XCTest
@testable import SkritaCore

final class GarminTrendsTests: XCTestCase {
    func testMissingValuesAndComparisonDecode() throws {
        let data = #"{"start":"2026-11-22","end":"2026-12-19","metrics":{"steps":{"values":[null,0,42],"count":2,"mean":21,"previous_count":0,"previous_mean":null}},"fetched_at":{}}"#.data(using: .utf8)!
        let result = try APIJSON.decoder().decode(GarminTrends.self, from: data)
        let metric = try XCTUnwrap(result.metrics["steps"])
        XCTAssertNil(metric.values[0])
        XCTAssertEqual(metric.values[1], 0)
        XCTAssertNil(metric.previousMean)
    }
}

extension GarminTrendsTests {
    func testDisplayFamilyAndSubtypeSearch() throws {
        let data = #"{"id":"one","name":"Synthetic","sport":"running","display_sport":"trail_running"}"#.data(using: .utf8)!
        let activity = try APIJSON.decoder().decode(ActivitySummary.self, from: data)
        XCTAssertTrue(ActivitySearchQuery(sport: "running").matches(activity))
        XCTAssertTrue(ActivitySearchQuery(sport: "trail_running").matches(activity))
        XCTAssertFalse(ActivitySearchQuery(sport: "road_biking").matches(activity))
        XCTAssertTrue(SportDisplay("resort_skiing").downhill)
        XCTAssertTrue(SportDisplay("mountain_biking").defaultCharts.contains("power"))
        XCTAssertEqual(LocalActivitySearch.page([activity], query: .init()).sports.count, 2)
    }

    func testSyntheticDeviceContracts() async throws {
        guard let url = ProcessInfo.processInfo.environment["SKRITA_TEST_URL"] else { throw XCTSkip("No synthetic server") }
        let client = try APIClient(endpoint: url, token: "", allowSimulatorHTTP: true)
        let coverage = try await client.garminCoverage()
        let trends = try await client.garminTrends(end: "2026-12-19")
        XCTAssertEqual(trends.metrics["resting_heart_rate"]?.values.count, 28)
        for span in ["1mo", "3mo", "1yr", "3yr", "all"] {
            let series = try await client.garminTrends(end: "2026-12-19", span: span)
            XCTAssertEqual(series.span, span)
            XCTAssertEqual(series.bucketEnds?.last, series.end)
            XCTAssertEqual(series.bucketStarts?.first, series.start)
            for metric in series.metrics.values {
                XCTAssertEqual(metric.values.count, series.bucketStarts?.count)
                XCTAssertEqual(metric.bucketCounts?.reduce(0, +), metric.count)
            }
        }
        let full = try await client.trainingSeries(start: nil, end: "2026-12-19")
        XCTAssertEqual(full.days.first?.date, "2026-01-01")
        for span in ["28D", "3Y", "ALL"] {
            let progress = try await client.progress(range: span, timezone: "UTC", asOf: "2026-12-19")
            XCTAssertEqual(progress.range, span)
            XCTAssertEqual(progress.buckets.reduce(0) { $0 + $1.count }, progress.totals.count)
        }
        if coverage.imports > 0 {
            let page = try await client.searchActivities(.init(sport: "mountain_biking"))
            let row = try XCTUnwrap(page.items.first)
            let detail = try await client.activityDetail(row.id)
            XCTAssertEqual(detail.garmin?.values["grit"], 38.4)
            XCTAssertEqual(detail.terrain?.legs.count, 1)
            XCTAssertEqual(row.presentationSport, "mountain_biking")
        }
    }
}
