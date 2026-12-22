import Foundation

/// Home cards (`GET /api/home`, capability `home_cards`). Methods: docs/ALGORITHMS.md § Home cards.
public struct HomeMissing: Codable, Sendable {
    public let distanceM: Int
    public let elevationGainM: Int
    public let movingTimeS: Int
}

public struct HomeTotals: Codable, Sendable {
    public let count: Int
    public let distanceM: Double
    public let elevationGainM: Double
    public let movingTimeS: Double
    public let missing: HomeMissing
}

/// A dated bucket with totals (weekly chart, progress buckets).
public struct HomePeriod: Codable, Identifiable, Sendable {
    public var id: String { start }
    public let start: String
    public let end: String
    public let count: Int
    public let distanceM: Double
    public let elevationGainM: Double
    public let movingTimeS: Double
    public let missing: HomeMissing
}

public enum HomeMetric: String, CaseIterable, Identifiable, Sendable {
    case distance, elevation, time, count
    public var id: String { rawValue }

    public func value(_ totals: HomeTotals) -> Double {
        switch self {
        case .distance: return totals.distanceM
        case .elevation: return totals.elevationGainM
        case .time: return totals.movingTimeS
        case .count: return Double(totals.count)
        }
    }

    public func value(_ period: HomePeriod) -> Double {
        switch self {
        case .distance: return period.distanceM
        case .elevation: return period.elevationGainM
        case .time: return period.movingTimeS
        case .count: return Double(period.count)
        }
    }

    public func missing(_ totals: HomeTotals) -> Int {
        switch self {
        case .distance: return totals.missing.distanceM
        case .elevation: return totals.missing.elevationGainM
        case .time: return totals.missing.movingTimeS
        case .count: return 0
        }
    }
}

public struct HomeCards: Codable, Sendable {
    public struct SportCount: Codable, Identifiable, Sendable {
        public var id: String { sport }
        public let sport: String
        public let count: Int
    }
    public struct ThisWeek: Codable, Sendable {
        public let start: String
        public let end: String
        public let totals: HomeTotals
        public let weeks: [HomePeriod]
    }
    public struct Streak: Codable, Sendable {
        public struct Run: Codable, Identifiable, Sendable {
            public var id: String { start }
            public let start: String
            public let end: String
            public let weeks: Int
        }
        public let currentWeeks: Int
        public let currentStart: String?
        public let currentIncludesThisWeek: Bool
        public let longestWeeks: Int
        public let longestStart: String?
        public let longestEnd: String?
        public let activeWeeks: Int
        public let runs: [Run]
    }
    public struct LogActivity: Codable, Identifiable, Sendable {
        public let id: String
        public let name: String
        public let sport: String
        public let durationS: Double?
        public let durationBasis: String?
        public let distanceM: Double?
    }
    public struct LogDay: Codable, Identifiable, Sendable {
        public var id: String { date }
        public let date: String
        public let activities: [LogActivity]
    }
    public struct LogWeek: Codable, Sendable {
        public let start: String
        public let end: String
        public let days: [LogDay]
        public let truncated: Int
    }
    public struct TrainingLog: Codable, Sendable {
        public let thisWeek: LogWeek
        public let lastWeek: LogWeek
    }
    public struct FitnessDay: Codable, Identifiable, Sendable {
        public var id: String { date }
        public let date: String
        public let fitness: Double?
        public let fatigue: Double?
        public let form: Double?
        public let load: Double?
    }
    public struct Fitness: Codable, Sendable {
        public let method: String
        public let version: String
        public let timezone: String
        public let fitnessDays: Double
        public let fatigueDays: Double
        public let current: Double?
        public let fatigue: Double?
        public let form: Double?
        public let change30Days: Double?
        public let flags: [String]
        public let pendingActivityCount: Int
        public let days: [FitnessDay]
    }
    public struct LoadWeek: Codable, Identifiable, Sendable {
        public var id: String { start }
        public let start: String
        public let end: String
        public let total: Double
        public let scored: Int
        public let unscored: Int
        public let pending: Int
    }
    public struct Band: Codable, Sendable {
        public let low: Double
        public let high: Double
        public let weeksUsed: Int
        public let windowWeeks: Int
        public let method: String
    }
    public struct LoadActivity: Codable, Identifiable, Sendable {
        public let id: String
        public let name: String
        public let sport: String
        public let date: String
        public let load: Double?
        public let state: String
    }
    public struct WeeklyLoad: Codable, Sendable {
        public let method: String
        public let label: String
        public let thisWeek: LoadWeek
        public let lastWeek: LoadWeek
        public let band: Band?
        public let bandReason: String?
        public let status: String
        public let thisWeekCumulative: [Double?]
        public let lastWeekCumulative: [Double?]
        public let weeks: [LoadWeek]
        public let activities: [LoadActivity]
        public let activitiesTruncated: Int
    }
    public struct Zones: Codable, Sendable {
        public let days: Int
        public let start: String
        public let end: String
        public let zoneSeconds: [Double]
        public let belowZoneSeconds: Double
        public let priorZoneSeconds: [Double]
        public let priorBelowZoneSeconds: Double
        public let activityCount: Int
        public let excludedCount: Int
        public let topZone: Int?
        public let topZoneChangeS: Double?
    }
    public struct Effort: Codable, Identifiable, Sendable {
        public let id: String
        public let activityId: String
        public let activityName: String
        public let sport: String
        public let kind: String
        public let target: Double
        public let value: Double
        public let start: String
        public let date: String
    }
    public struct BestEfforts: Codable, Sendable {
        public let ranking: String
        public let items: [Effort]
    }
    public struct MonthDay: Codable, Identifiable, Sendable {
        public var id: String { date }
        public let date: String
        public let count: Int
        public let distanceM: Double
        public let elevationGainM: Double
        public let movingTimeS: Double

        public func value(_ metric: HomeMetric) -> Double {
            switch metric {
            case .distance: return distanceM
            case .elevation: return elevationGainM
            case .time: return movingTimeS
            case .count: return Double(count)
            }
        }
    }
    public struct MonthSeries: Codable, Sendable {
        public let start: String
        public let end: String
        public let days: [MonthDay]
    }
    public struct Monthly: Codable, Sendable {
        public let thisMonth: MonthSeries
        public let lastMonth: MonthSeries
        public let thisMonthTotals: HomeTotals
        public let lastMonthSameDayTotals: HomeTotals
        public let lastMonthTotals: HomeTotals
        public let sameDay: String
    }

    public let version: String
    public let timezone: String
    public let asOf: String
    public let sport: String?
    public let weekStart: String
    public let sports: [SportCount]
    public let activityCount: Int
    public let undatedCount: Int
    public let pendingAnalysisCount: Int
    public let thisWeek: ThisWeek
    public let streak: Streak
    public let trainingLog: TrainingLog
    public let fitness: Fitness
    public let weeklyLoad: WeeklyLoad
    public let zones: Zones
    public let bestEfforts: BestEfforts
    public let monthly: Monthly
}

/// `GET /api/progress`: one range with all four metrics, so metric chips switch locally.
public struct HomeProgress: Codable, Sendable {
    public struct Change: Codable, Sendable {
        public let count: Double?
        public let distanceM: Double?
        public let elevationGainM: Double?
        public let movingTimeS: Double?

        public func value(_ metric: HomeMetric) -> Double? {
            switch metric {
            case .distance: return distanceM
            case .elevation: return elevationGainM
            case .time: return movingTimeS
            case .count: return count
            }
        }
    }
    public static let ranges = ["7D", "28D", "1M", "3M", "6M", "YTD", "1Y", "3Y", "ALL"]

    public let version: String
    public let range: String
    public let timezone: String
    public let asOf: String
    public let sport: String?
    public let start: String
    public let end: String
    public let priorStart: String
    public let priorEnd: String
    public let bucket: String
    public let totals: HomeTotals
    public let priorTotals: HomeTotals
    public let changePct: Change
    public let buckets: [HomePeriod]
}

/// Home and progress values of the fictional library bundled for demo mode.
public struct DemoHome: Codable, Sendable {
    public let asOf: String
    public let timezone: String
    public let home: [String: HomeCards]
    public let progress: [String: [String: HomeProgress]]

    public func cards(sport: String?) -> HomeCards? { home[sport ?? "all"] }
    public func progress(range: String, sport: String?) -> HomeProgress? { progress[sport ?? "all"]?[range] }
}

extension APIJSON {
    private static let demoHomeValues = Result {
        guard let url = Bundle.module.url(forResource: "demo-home", withExtension: "json") else { throw APIError.invalidResponse }
        return try decoder().decode(DemoHome.self, from: Data(contentsOf: url))
    }

    public static func demoHome() throws -> DemoHome { try demoHomeValues.get() }

    /// A local calendar date (`YYYY-MM-DD`) at noon in the given zone, for chart axes.
    public static func day(_ text: String, timeZone: TimeZone = .current) -> Date? {
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.timeZone = timeZone
        formatter.dateFormat = "yyyy-MM-dd HH:mm"
        return formatter.date(from: text + " 12:00")
    }
}

extension APIClient {
    static func validHomeQuery(_ timezone: String, sport: String?, asOf: String?) -> Bool {
        let allowed = CharacterSet.alphanumerics.union(CharacterSet(charactersIn: "_-+/"))
        guard !timezone.isEmpty, timezone.count <= 64, timezone.unicodeScalars.allSatisfy(allowed.contains) else { return false }
        if let sport, sport.isEmpty || sport.count > 64 || !sport.unicodeScalars.allSatisfy(allowed.contains) { return false }
        if let asOf, asOf.range(of: #"^\d{4}-\d{2}-\d{2}$"#, options: .regularExpression) == nil { return false }
        return true
    }

    static func homeQuery(_ timezone: String, sport: String?, asOf: String?) -> [URLQueryItem] {
        var items = [URLQueryItem(name: "tz", value: timezone)]
        if let sport { items.append(URLQueryItem(name: "sport", value: sport)) }
        if let asOf { items.append(URLQueryItem(name: "as_of", value: asOf)) }
        return items
    }

    /// Home cards for the week containing `asOf` (default: today) in `timezone`.
    public func home(timezone: String = TimeZone.current.identifier, sport: String? = nil, asOf: String? = nil) async throws -> HomeCards {
        guard Self.validHomeQuery(timezone, sport: sport, asOf: asOf) else { throw APIError.invalidResponse }
        return try await get("api/home", query: Self.homeQuery(timezone, sport: sport, asOf: asOf))
    }

    /// Progress totals and buckets for one range (7D, 1M, 3M, 6M, YTD, 1Y).
    public func progress(range: String, timezone: String = TimeZone.current.identifier, sport: String? = nil, asOf: String? = nil) async throws -> HomeProgress {
        guard HomeProgress.ranges.contains(range), Self.validHomeQuery(timezone, sport: sport, asOf: asOf) else { throw APIError.invalidResponse }
        return try await get("api/progress", query: Self.homeQuery(timezone, sport: sport, asOf: asOf) + [URLQueryItem(name: "range", value: range)])
    }
}
