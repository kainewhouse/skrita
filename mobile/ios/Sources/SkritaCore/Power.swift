import Foundation

/// One activity's server-calculated power analysis (capability `power_analysis`).
public struct ActivityPower: Codable, Sendable {
    public struct Point: Codable, Identifiable, Sendable {
        public var id: Int { durationS }
        public let durationS: Int
        public let powerW: Double
    }
    public struct Zone: Codable, Identifiable, Sendable {
        public var id: Int { zone }
        public let zone: Int
        public let lowerW: Double
        public let upperW: Double?
        public let seconds: Double
    }
    public struct Result: Codable, Sendable {
        public let curve: [Point]
        public let averagePowerW: Double?
        public let maximumPowerW: Double?
        public let workJ: Double?
        public let weightedPowerW: Double?
        public let coverage: Double?
        public let ftpW: Double?
        public let ftpEffectiveFrom: String?
        public let variabilityIndex: Double?
        public let intensity: Double?
        public let load: Double?
        public let zones: [Zone]
        public let warnings: [String]
        public var hasPower: Bool { !warnings.contains("no_power_data") }
    }
    public let state: String
    public let result: Result?
}

/// Best mean power per duration across one sport; sports are never pooled.
public struct PowerCurve: Codable, Sendable {
    public struct Point: Codable, Identifiable, Sendable {
        public var id: Int { durationS }
        public let durationS: Int
        public let powerW: Double
        public let activityId: String
        public let activityName: String
        public let date: String?
    }
    public let sport: String?
    public let group: String?
    public let sports: [HomeCards.SportCount]
    public let activityCount: Int
    public let excludedActivityCount: Int
    public let pendingActivityCount: Int
    public let points: [Point]
}

/// Configured FTP values beside monthly estimates. Estimates are never applied.
public struct FtpHistory: Codable, Sendable {
    public struct Configured: Codable, Identifiable, Sendable {
        public var id: String { effectiveFrom }
        public let effectiveFrom: String
        public let ftpW: Double
    }
    public struct Estimate: Codable, Identifiable, Sendable {
        public var id: String { month }
        public let month: String
        public let date: String
        public let activityName: String
        public let bestPowerW: Double
        public let estimatedFtpW: Double
    }
    public let sport: String?
    public let group: String?
    public let configured: [Configured]
    public let estimates: [Estimate]
}

extension APIClient {
    public func activityPower(_ id: String) async throws -> ActivityPower {
        try await get("api/activities/\(id)/power")
    }

    /// `start` is an inclusive local day (YYYY-MM-DD); nil means all time.
    public func powerCurve(sport: String? = nil, start: String? = nil, end: String? = nil,
                           timezone: String = TimeZone.current.identifier) async throws -> PowerCurve {
        var query = Self.powerQuery(sport, timezone)
        if let start { query.append(URLQueryItem(name: "start", value: start)) }
        if let end { query.append(URLQueryItem(name: "end", value: end)) }
        return try await get("api/power/curve", query: query)
    }

    public func ftpHistory(sport: String? = nil, timezone: String = TimeZone.current.identifier) async throws -> FtpHistory {
        try await get("api/power/ftp", query: Self.powerQuery(sport, timezone))
    }

    private static func powerQuery(_ sport: String?, _ timezone: String) -> [URLQueryItem] {
        [URLQueryItem(name: "tz", value: timezone)] + (sport.map { [URLQueryItem(name: "sport", value: $0)] } ?? [])
    }
}
