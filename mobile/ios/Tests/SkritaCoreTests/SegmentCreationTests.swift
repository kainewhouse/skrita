import Foundation
import XCTest
@testable import SkritaCore

private actor SegmentTransport: HTTPTransport {
    var request: URLRequest?
    var status = 201
    func setStatus(_ value: Int) { status = value }
    func recorded() -> URLRequest? { request }
    func send(_ request: URLRequest) async throws -> (Data, HTTPURLResponse) {
        self.request = request
        return (Data("{}".utf8), HTTPURLResponse(url: request.url!, statusCode: status, httpVersion: nil, headerFields: nil)!)
    }
}

final class SegmentCreationTests: XCTestCase {
    func testCreateAndConflict() async throws {
        let transport = SegmentTransport()
        let client = try APIClient(endpoint: "http://localhost:8765", token: "", allowSimulatorHTTP: true, transport: transport)
        let id = "01234567-89ab-cdef-0123-456789abcdef"
        try await client.createSegment(activityID: id, startIndex: 20, endIndex: 90, name: "Trail", expectedStreamHash: "hash", expectedSport: "running")
        let recorded = await transport.recorded()
        let request = try XCTUnwrap(recorded)
        XCTAssertEqual(request.httpMethod, "POST")
        XCTAssertEqual(request.url?.path, "/api/segments")
        XCTAssertEqual(request.value(forHTTPHeaderField: "X-Skrita-Client"), "local")
        let body = try XCTUnwrap(JSONSerialization.jsonObject(with: XCTUnwrap(request.httpBody)) as? [String: Any])
        XCTAssertEqual(body["activity_id"] as? String, id)
        XCTAssertEqual(body["start_index"] as? Int, 20)
        XCTAssertEqual(body["end_index"] as? Int, 90)
        XCTAssertEqual(body["expected_stream_hash"] as? String, "hash")
        XCTAssertEqual(body["expected_sport"] as? String, "running")
        await transport.setStatus(409)
        do {
            try await client.createSegment(activityID: id, startIndex: 20, endIndex: 90, name: "Trail")
            XCTFail("Expected conflict")
        } catch let error as APIError { XCTAssertEqual(error, .http(409)) }
    }
}
