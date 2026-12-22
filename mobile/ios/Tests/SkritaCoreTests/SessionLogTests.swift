import XCTest
@testable import SkritaCore

final class SessionLogTests: XCTestCase {
    func testTheDemoShowsADoneAndAPlannedSession() async throws {
        XCTAssertTrue(try APIJSON.demo().library.capabilities.features.contains("session_log"))
        let log = try await APIClient.demo().sessionLog(today: APIJSON.demoToday)
        XCTAssertFalse(log.about.isEmpty)
        XCTAssertEqual(log.entries.map(\.day), ["2026-04-16", "2026-04-13"])
        XCTAssertEqual(log.entries.map(\.strength), [true, false])
        XCTAssertNil(log.entries[0].pain)
    }

    func testWritesSendWhatTheServerExpects() async throws {
        let transport = Recorder()
        let client = try APIClient(endpoint: "https://demo.invalid", token: String(repeating: "demo", count: 8), transport: transport)
        transport.status = 201
        try await client.addToLog(SessionLogDraft(day: "2026-04-15", text: "Squats", strength: true, minutes: nil, pain: 0))
        var request = try XCTUnwrap(transport.request)
        XCTAssertEqual(request.httpMethod, "POST")
        XCTAssertEqual(request.value(forHTTPHeaderField: "Content-Type"), "application/json")
        let body = try XCTUnwrap(JSONSerialization.jsonObject(with: request.httpBody!) as? [String: Any])
        XCTAssertEqual(body["day"] as? String, "2026-04-15")
        XCTAssertEqual(body["pain"] as? Int, 0)
        XCTAssertNil(body["minutes"])
        transport.status = 200
        try await client.deleteFromLog("abc")
        request = try XCTUnwrap(transport.request)
        XCTAssertEqual(request.httpMethod, "DELETE")
        XCTAssertEqual(request.url?.path, "/api/log/abc")
        transport.status = 422
        do { try await client.setAbout("x"); XCTFail("Expected an error") }
        catch let error as APIError { XCTAssertEqual(error, .http(422)) }
    }

    private final class Recorder: HTTPTransport, @unchecked Sendable {
        var request: URLRequest?
        var status = 200
        func send(_ request: URLRequest) async throws -> (Data, HTTPURLResponse) {
            self.request = request
            return (Data("{}".utf8), HTTPURLResponse(url: request.url!, statusCode: status, httpVersion: nil, headerFields: nil)!)
        }
    }
}
