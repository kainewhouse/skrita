import Foundation

public struct GarminSource: Codable, Sendable {
    public struct Phase: Codable, Identifiable, Sendable {
        public var id: String { kind }
        public let kind: String
        public let durationS: Double
        public let distanceM, count: Double?
    }
    public let values: [String: Double]
    public let phases: [Phase]
    public let effect: String?
    public let hasDetail: Bool
}

public struct TerrainSummary: Codable, Sendable {
    public struct Leg: Codable, Identifiable, Sendable {
        public var id: String { start }
        public let start, end: String
        public let durationS, riseM, verticalMPerHour: Double
    }
    public let version: String
    public let reversalM: Double
    public let total: Int
    public let legs: [Leg]
}

public struct GarminCoverage: Decodable, Sendable {
    public let imports, details, datasets, errors, openChanges: Int
    public let lastAttempt: String?
}

extension APIClient {
    public func garminCoverage() async throws -> GarminCoverage {
        try await get("api/garmin/coverage")
    }
}
