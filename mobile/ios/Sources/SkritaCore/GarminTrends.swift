import Foundation

public struct GarminTrends: Decodable, Sendable {
    public struct Metric: Decodable, Sendable {
        public let values: [Double?]
        public let count, previousCount: Int
        public let mean, previousMean: Double?
    }
    public let start, end: String
    public let metrics: [String: Metric]
    public let fetchedAt: [String: String]
}

extension APIClient {
    public func garminTrends(end: String) async throws -> GarminTrends {
        try await get("api/garmin/trends", query: [URLQueryItem(name: "end", value: end)])
    }
}
