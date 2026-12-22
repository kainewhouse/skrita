import XCTest
@testable import SkritaCore

final class CoachTests: XCTestCase {
    func testAServerWithoutANoteDecodes() throws {
        let body = #"{"running":true,"error":null,"note":null,"providers":["Model X"]}"#
        let state = try APIJSON.decoder().decode(CoachState.self, from: Data(body.utf8))
        XCTAssertTrue(state.running)
        XCTAssertNil(state.note)
        XCTAssertFalse(CoachState.stopped(state).running)
        XCTAssertEqual(CoachState.stopped(state).providers, ["Model X"])
    }

    func testTheDemoHoldsAnExampleForItsOwnDay() async throws {
        XCTAssertTrue(try APIJSON.demo().library.capabilities.features.contains("coach"))
        let state = try await APIClient.demo().coach()
        let note = try XCTUnwrap(state.note)
        XCTAssertFalse(state.running)
        XCTAssertEqual(note.asOf, APIJSON.demoToday)
        XCTAssertEqual(note.days.map(\.date), ["2026-04-15", "2026-04-16", "2026-04-17"])
        XCTAssertNotNil(note.written)
    }

    func testTheDemoNeverAsksAModel() async throws {
        do {
            _ = try await APIClient.demo().askCoach(asOf: APIJSON.demoToday, timezone: "UTC", units: .metric)
            XCTFail("Expected a refusal")
        } catch let error as APIError { XCTAssertEqual(error, .http(404)) }
    }

    func testAskingSendsTheDayTimezoneAndUnits() async throws {
        let transport = Recorder()
        let client = try APIClient(endpoint: "https://demo.invalid", token: String(repeating: "demo", count: 8), transport: transport)
        let state = try await client.askCoach(asOf: "2026-04-15", timezone: "America/Denver", units: .imperial)
        XCTAssertTrue(state.running)
        let request = try XCTUnwrap(transport.request)
        XCTAssertEqual(request.httpMethod, "POST")
        XCTAssertEqual(request.value(forHTTPHeaderField: "X-Skrita-Client"), "local")
        let query = URLComponents(url: request.url!, resolvingAgainstBaseURL: false)?.queryItems ?? []
        XCTAssertEqual(query.map { "\($0.name)=\($0.value ?? "")" }, ["tz=America/Denver", "as_of=2026-04-15", "units=imperial"])
    }

    private final class Recorder: HTTPTransport, @unchecked Sendable {
        var request: URLRequest?
        func send(_ request: URLRequest) async throws -> (Data, HTTPURLResponse) {
            self.request = request
            let body = #"{"running":true,"error":null,"note":null,"providers":[]}"#
            return (Data(body.utf8), HTTPURLResponse(url: request.url!, statusCode: 202, httpVersion: nil, headerFields: nil)!)
        }
    }
}
