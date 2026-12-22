import Foundation
import XCTest
@testable import SkritaCore

private actor RecordingTransport: HTTPTransport {
    var requests: [URLRequest] = []
    func seen() -> [URLRequest] { requests }

    func send(_ request: URLRequest) async throws -> (Data, HTTPURLResponse) {
        requests.append(request)
        let demo = try APIJSON.demoHome()
        let encoder = JSONEncoder()
        encoder.keyEncodingStrategy = .convertToSnakeCase
        let data: Data
        switch request.url!.path {
        case "/api/home": data = try encoder.encode(demo.cards(sport: nil))
        case "/api/progress": data = try encoder.encode(demo.progress(range: "1M", sport: nil))
        default: data = Data("{}".utf8)
        }
        return (data, HTTPURLResponse(url: request.url!, statusCode: 200, httpVersion: nil, headerFields: nil)!)
    }
}

final class HomeTests: XCTestCase {
    func testSyntheticHomeFixtureContract() throws {
        let demo = try APIJSON.demoHome()
        XCTAssertEqual(demo.asOf, APIJSON.demoToday)
        let cards = try XCTUnwrap(demo.cards(sport: nil))
        XCTAssertEqual(cards.version, "1.0.0")
        XCTAssertEqual(cards.weekStart, "monday")
        XCTAssertEqual(cards.thisWeek.weeks.count, 12)
        XCTAssertEqual(cards.thisWeek.weeks.last?.start, cards.thisWeek.start)
        XCTAssertEqual(cards.thisWeek.totals.count, cards.thisWeek.weeks.last?.count)
        XCTAssertGreaterThan(cards.streak.currentWeeks, 0)
        XCTAssertGreaterThanOrEqual(cards.streak.longestWeeks, cards.streak.currentWeeks)
        XCTAssertEqual(cards.trainingLog.thisWeek.days.count, 7)
        XCTAssertEqual(cards.fitness.days.count, 90)
        XCTAssertNotNil(cards.fitness.current)
        XCTAssertNotNil(cards.fitness.change30Days)
        XCTAssertEqual(cards.weeklyLoad.label, "Skrita HRR zone load")
        XCTAssertEqual(cards.weeklyLoad.thisWeekCumulative.count, 7)
        XCTAssertNil(cards.weeklyLoad.thisWeekCumulative.last ?? nil)
        XCTAssertNotNil(cards.weeklyLoad.band)
        XCTAssertEqual(cards.zones.zoneSeconds.count, 5)
        XCTAssertEqual(cards.bestEfforts.ranking, "current_library")
        XCTAssertFalse(cards.bestEfforts.items.isEmpty)
        XCTAssertEqual(cards.monthly.lastMonth.days.count, 31)
        // Sport keys stay snake_case; per-sport cards are filtered.
        let skiing = try XCTUnwrap(demo.cards(sport: "cross_country_skiing"))
        XCTAssertEqual(skiing.sport, "cross_country_skiing")
        XCTAssertLessThan(skiing.activityCount, cards.activityCount)
        XCTAssertTrue(skiing.bestEfforts.items.allSatisfy { $0.sport == "cross_country_skiing" })
        for range in HomeProgress.ranges {
            let progress = try XCTUnwrap(demo.progress(range: range, sport: nil))
            XCTAssertEqual(progress.range, range)
            XCTAssertEqual(progress.totals.count, progress.buckets.reduce(0) { $0 + $1.count })
            XCTAssertNotNil(demo.progress(range: range, sport: "running"))
        }
        XCTAssertEqual(HomeMetric.time.value(cards.thisWeek.totals), cards.thisWeek.totals.movingTimeS)
        XCTAssertNotNil(APIJSON.day("2026-04-15"))
    }

    func testHomeRequestsCarryTimezoneAndRejectInvalidQueries() async throws {
        let transport = RecordingTransport()
        let client = try APIClient(endpoint: "https://library.example", token: String(repeating: "t", count: 43), transport: transport)
        let cards = try await client.home(timezone: "America/Denver", sport: "running", asOf: "2026-04-15")
        XCTAssertEqual(cards.asOf, "2026-04-15")
        _ = try await client.progress(range: "1M", timezone: "America/Denver")
        for bad in [("Mars Base", nil as String?, nil as String?), ("UTC", "run&x=1", nil), ("UTC", nil, "15/04/2026")] {
            do { _ = try await client.home(timezone: bad.0, sport: bad.1, asOf: bad.2); XCTFail("Expected rejection") }
            catch let error as APIError { XCTAssertEqual(error, .invalidResponse) }
        }
        do { _ = try await client.progress(range: "2W", timezone: "UTC"); XCTFail("Expected rejection") }
        catch let error as APIError { XCTAssertEqual(error, .invalidResponse) }
        let requests = await transport.seen()
        XCTAssertEqual(requests.count, 2)
        let home = try XCTUnwrap(URLComponents(url: requests[0].url!, resolvingAgainstBaseURL: false))
        XCTAssertEqual(home.path, "/api/home")
        XCTAssertEqual(Set(home.queryItems ?? []), [URLQueryItem(name: "tz", value: "America/Denver"),
            URLQueryItem(name: "sport", value: "running"), URLQueryItem(name: "as_of", value: "2026-04-15")])
        XCTAssertTrue(requests.allSatisfy { $0.value(forHTTPHeaderField: "Authorization") == "Bearer " + String(repeating: "t", count: 43) })
        let progress = try XCTUnwrap(URLComponents(url: requests[1].url!, resolvingAgainstBaseURL: false))
        XCTAssertTrue(progress.queryItems?.contains(URLQueryItem(name: "range", value: "1M")) == true)
    }

    func testOptionalLiveHomeContract() async throws {
        guard let endpoint = ProcessInfo.processInfo.environment["SKRITA_TEST_URL"] else {
            throw XCTSkip("Set SKRITA_TEST_URL to an isolated synthetic backend for the live contract test")
        }
        let client = try APIClient(endpoint: endpoint, token: "", allowSimulatorHTTP: true)
        let snapshot = try await client.fetchSnapshot()
        XCTAssertTrue(snapshot.library.capabilities.features.contains("home_cards"))
        // The three fictional demo rides are on 2026-01-01, 01-03 and 01-05 (Denver mornings).
        let cards = try await client.home(timezone: "America/Denver", asOf: "2026-01-07")
        XCTAssertEqual(cards.thisWeek.start, "2026-01-05")
        XCTAssertEqual(cards.thisWeek.totals.count, 1)
        XCTAssertEqual(cards.streak.currentWeeks, 2)
        XCTAssertEqual(cards.trainingLog.lastWeek.days.flatMap(\.activities).count, 2)
        XCTAssertEqual(cards.sports.map(\.sport), ["cycling"])
        XCTAssertEqual(cards.bestEfforts.ranking, "current_library")
        let progress = try await client.progress(range: "1M", timezone: "America/Denver", asOf: "2026-01-07")
        XCTAssertEqual(progress.totals.count, 3)
        XCTAssertNil(progress.changePct.count)
    }
}
