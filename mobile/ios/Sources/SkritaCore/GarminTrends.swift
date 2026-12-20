import Foundation

public struct GarminTrends: Decodable, Sendable {
    public struct Metric: Decodable, Sendable {
        public let values: [Double?]
        public let bucketCounts: [Int]?
        public let count, previousCount: Int
        public let mean, previousMean: Double?
    }
    public let start, end: String
    public let span, granularity: String?
    public let bucketStarts, bucketEnds: [String]?
    public let dayCount: Int?
    public let metrics: [String: Metric]
    public let fetchedAt: [String: String]
}

extension APIClient {
    public func garminTrends(end: String, span: String = "28d") async throws -> GarminTrends {
        let result: GarminTrends = try await get("api/garmin/trends", query: [
            URLQueryItem(name: "end", value: end), URLQueryItem(name: "span", value: span)
        ])
        guard result.end == end, (result.span ?? "28d") == span else { throw APIError.invalidResponse }
        return result
    }
}
