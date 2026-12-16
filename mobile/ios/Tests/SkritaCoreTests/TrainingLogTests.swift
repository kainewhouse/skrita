import Foundation
import XCTest
@testable import SkritaCore

private actor TrainingTransport: HTTPTransport {
    var requests: [URLRequest] = []
    func seen() -> [URLRequest] { requests }
    func send(_ request: URLRequest) async throws -> (Data, HTTPURLResponse) {
        requests.append(request)
        let totals = #"{"count":1,"distance_m":1200,"duration_s":600,"moving_time_s":0,"pr_count":1,"missing":{"distance_m":0,"duration_s":0,"moving_time_s":1}}"#
        let shared = #""version":"1.0.0","timezone":"America/Denver","week_start":"monday","year":2026,"sport":null,"sports":[{"sport":"running","count":1}],"excluded_undated_count":0,"pending_analysis_count":1,"tag_filter_available":false,"#
        let body: String
        if request.url!.path.hasSuffix("/log") {
            body = "{\(shared)\"month\":4,\"totals\":\(totals),\"weeks\":[{\"start\":\"2026-04-13\",\"end\":\"2026-04-19\",\"totals\":\(totals),\"days\":[{\"date\":\"2026-04-15\",\"in_month\":true,\"totals\":\(totals),\"activities\":[{\"id\":\"synthetic\",\"name\":\"Run\",\"sport\":\"running\",\"start\":\"2026-04-15T12:00:00Z\",\"distance_m\":1200,\"duration_s\":600,\"duration_basis\":\"elapsed\",\"pr_count\":1}],\"truncated\":0}]}]}"
        } else {
            body = "{\(shared)\"totals\":\(totals),\"months\":[{\"month\":4,\"start\":\"2026-04-01\",\"end\":\"2026-04-30\",\"totals\":\(totals),\"days\":[{\"date\":\"2026-04-15\",\"totals\":\(totals)}]}]}"
        }
        return (Data(body.utf8), HTTPURLResponse(url: request.url!, statusCode: 200, httpVersion: nil, headerFields: nil)!)
    }
}

final class TrainingLogTests: XCTestCase {
    func testLiveTrainingCalendarContract() async throws {
        guard let endpoint = ProcessInfo.processInfo.environment["SKRITA_TEST_URL"] else {
            throw XCTSkip("Set SKRITA_TEST_URL to an isolated synthetic backend")
        }
        let client = try APIClient(endpoint: endpoint, token: "", allowSimulatorHTTP: true)
        let calendar = try await client.trainingCalendar(year: 2024, timezone: "America/Denver")
        XCTAssertEqual(calendar.months.count, 12)
        XCTAssertEqual(calendar.months[1].days.count, 29)
        let log = try await client.trainingLog(year: 2024, month: 2, timezone: "America/Denver")
        XCTAssertEqual(log.weekStart, "monday")
        XCTAssertTrue(log.weeks.allSatisfy { $0.days.count == 7 })
        XCTAssertEqual(log.totals.count, calendar.months[1].totals.count)
        XCTAssertEqual(log.totals.distanceM, calendar.months[1].totals.distanceM)
        // The synthetic rides are fixed on 2026-01-01, -03 and -05 (the UI test navigates there).
        let january = try await client.trainingLog(year: 2026, month: 1, timezone: "UTC")
        XCTAssertEqual(january.totals.count, 3)
        XCTAssertEqual(january.weeks.first?.start, "2025-12-29")
        XCTAssertEqual(january.weeks.first?.totals.count, 2)
        XCTAssertEqual(january.weeks.dropFirst().first?.days.first?.activities.first?.name, "Demo ride 5 — synthetic")
    }

    func testCalendarContractAndRequests() async throws {
        let transport = TrainingTransport()
        let client = try APIClient(endpoint: "https://library.example", token: String(repeating: "t", count: 43), transport: transport)
        let log = try await client.trainingLog(year: 2026, month: 4, timezone: "America/Denver", sport: "running")
        XCTAssertEqual(log.weeks.first?.days.first?.activities.first?.durationBasis, "elapsed")
        XCTAssertEqual(log.totals.missing.movingTimeS, 1)
        XCTAssertFalse(log.tagFilterAvailable)
        let calendar = try await client.trainingCalendar(year: 2026, timezone: "America/Denver")
        XCTAssertEqual(calendar.months.first?.days.first?.date, "2026-04-15")
        XCTAssertEqual(calendar.totals.prCount, 1)
        let requests = await transport.seen()
        let components = try XCTUnwrap(URLComponents(url: requests[0].url!, resolvingAgainstBaseURL: false))
        XCTAssertEqual(components.path, "/api/training/log")
        XCTAssertEqual(Set(components.queryItems ?? []), [URLQueryItem(name: "year", value: "2026"), URLQueryItem(name: "month", value: "4"), URLQueryItem(name: "tz", value: "America/Denver"), URLQueryItem(name: "sport", value: "running"), URLQueryItem(name: "limit", value: "40")])
        do { _ = try await client.trainingLog(year: 2026, month: 13); XCTFail("Invalid month") }
        catch let error as APIError { XCTAssertEqual(error, .invalidResponse) }
        do { _ = try await client.trainingCalendar(year: 2026, timezone: "bad zone"); XCTFail("Invalid timezone") }
        catch let error as APIError { XCTAssertEqual(error, .invalidResponse) }
    }
}
