import Foundation

/// Calendar-day totals are computed by the server in the requested time zone.
public struct TrainingLogTotals: Codable, Sendable {
    public struct Missing: Codable, Sendable {
        public let distanceM: Int
        public let durationS: Int
        public let movingTimeS: Int
    }
    public let count: Int
    public let distanceM: Double
    public let durationS: Double
    public let movingTimeS: Double
    public let prCount: Int
    public let missing: Missing
}

public struct TrainingLogActivity: Codable, Identifiable, Sendable {
    public let id: String
    public let name: String
    public let sport: String
    public let start: String
    public let distanceM: Double?
    public let durationS: Double?
    public let durationBasis: String?
    public let prCount: Int
}

public struct TrainingLogDay: Codable, Identifiable, Sendable {
    public var id: String { date }
    public let date: String
    public let inMonth: Bool
    public let totals: TrainingLogTotals
    public let activities: [TrainingLogActivity]
    public let truncated: Int
}

public struct TrainingLogWeek: Codable, Identifiable, Sendable {
    public var id: String { start }
    public let start: String
    public let end: String
    public let totals: TrainingLogTotals
    public let days: [TrainingLogDay]
}

public struct TrainingLogResponse: Codable, Sendable {
    public let version: String
    public let timezone: String
    public let weekStart: String
    public let year: Int
    public let month: Int
    public let sport: String?
    public let sports: [HomeCards.SportCount]
    public let excludedUndatedCount: Int
    public let pendingAnalysisCount: Int
    public let tagFilterAvailable: Bool
    public let totals: TrainingLogTotals
    public let weeks: [TrainingLogWeek]
}

public struct TrainingCalendarResponse: Codable, Sendable {
    public struct Day: Codable, Identifiable, Sendable {
        public var id: String { date }
        public let date: String
        public let totals: TrainingLogTotals
    }
    public struct Month: Codable, Identifiable, Sendable {
        public var id: Int { month }
        public let month: Int
        public let start: String
        public let end: String
        public let totals: TrainingLogTotals
        public let days: [Day]
    }
    public let version: String
    public let timezone: String
    public let weekStart: String
    public let year: Int
    public let sport: String?
    public let sports: [HomeCards.SportCount]
    public let excludedUndatedCount: Int
    public let pendingAnalysisCount: Int
    public let tagFilterAvailable: Bool
    public let totals: TrainingLogTotals
    public let months: [Month]
}

extension APIClient {
    public func trainingLog(year: Int, month: Int, timezone: String = TimeZone.current.identifier,
                            sport: String? = nil, limit: Int = 40) async throws -> TrainingLogResponse {
        guard (2...9998).contains(year), (1...12).contains(month), (1...100).contains(limit),
              Self.validHomeQuery(timezone, sport: sport, asOf: nil) else { throw APIError.invalidResponse }
        let query = Self.homeQuery(timezone, sport: sport, asOf: nil) + [
            URLQueryItem(name: "year", value: String(year)), URLQueryItem(name: "month", value: String(month)),
            URLQueryItem(name: "limit", value: String(limit))]
        return try await get("api/training/log", query: query)
    }

    public func trainingCalendar(year: Int, timezone: String = TimeZone.current.identifier,
                                 sport: String? = nil) async throws -> TrainingCalendarResponse {
        guard (2...9998).contains(year), Self.validHomeQuery(timezone, sport: sport, asOf: nil) else { throw APIError.invalidResponse }
        return try await get("api/training/calendar", query: Self.homeQuery(timezone, sport: sport, asOf: nil) + [URLQueryItem(name: "year", value: String(year))])
    }
}
