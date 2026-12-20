import Foundation

public struct DiscoveryResults: Decodable, Sendable {
    public let activityCount, scannedCount, usableCount: Int
    public let stale: Bool
    public let scanning, scanFailed: Bool?
    public let generatedAt: String?
    public let routes, suggestions: [DiscoveryItem]
}

public struct DiscoveryItem: Decodable, Identifiable, Sendable {
    public struct DatedActivity: Decodable, Sendable {
        public let activityId, start: String
    }
    public struct Point: Decodable, Sendable {
        public let latitude, longitude: Double
    }
    public let id, sport, kind, activityId, streamHash: String
    public let startIndex, endIndex: Int?
    public let distanceM: Double
    public let riseM: Double?
    public let activityIds: [String]
    public let firstYear, lastYear: Int?
    public let points: [Point]
    public let monthCounts: [Int]?
    public let activityDates: [DatedActivity]?

    public var title: String {
        switch kind {
        case "route": return "Repeated route"
        case "climb": return "Repeated climb"
        case "descent": return "Repeated descent"
        case "circuit": return "Repeated circuit"
        default: return "Repeated stretch"
        }
    }
}

extension APIClient {
    public func scanHistory() async throws {
        let (_, response) = try await send("POST", "api/discovery/scan")
        guard response.statusCode == 202 else { throw APIError.http(response.statusCode) }
    }

    public func discovery() async throws -> DiscoveryResults {
        try await get("api/discovery")
    }
}
