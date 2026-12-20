import Foundation

public extension APIClient {
    /// Creates a personal segment from inclusive original sample indices.
    func createSegment(activityID: String, startIndex: Int, endIndex: Int, name: String, expectedStreamHash: String? = nil, expectedSport: String? = nil) async throws {
        guard UUID(uuidString: activityID) != nil, startIndex >= 0, endIndex > startIndex,
              !name.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else { throw APIError.invalidResponse }
        var payload: [String: Any] = [
            "activity_id": activityID, "start_index": startIndex, "end_index": endIndex, "name": name
        ]
        if let expectedStreamHash { payload["expected_stream_hash"] = expectedStreamHash }
        if let expectedSport { payload["expected_sport"] = expectedSport }
        let body = try JSONSerialization.data(withJSONObject: payload)
        let (_, response) = try await send("POST", "api/segments", body: body, contentType: "application/json")
        guard response.statusCode == 201 else { throw APIError.http(response.statusCode) }
    }
}

extension APIClient {
    public func segmentGeometry(_ id: String, startIndex: Int?, endIndex: Int?) async throws -> ActivityCharts {
        guard UUID(uuidString: id) != nil else { throw APIError.invalidResponse }
        var query: [URLQueryItem] = []
        if let startIndex { query.append(.init(name: "start_index", value: String(startIndex))) }
        if let endIndex { query.append(.init(name: "end_index", value: String(endIndex))) }
        return try await get("api/activities/\(id)/segment-geometry", query: query)
    }
}
