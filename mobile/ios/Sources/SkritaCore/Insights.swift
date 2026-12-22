import Foundation

/// Training and recovery guidance calculated by the server (`insights`). The phone only presents it.
public struct Insights: Decodable, Sendable {
    /// Last night's reading and recent average against the personal normal range.
    public struct Reading: Decodable, Sendable {
        public let last, average: Double?
        public let averageNights: Int
        public let normalLow, normalHigh: Double?
        public let position: String?
        public let expected, typical, unexpectedSd: Double?
    }
    public struct Today: Decodable, Sendable {
        /// recover, easy, steady, ready or unknown.
        public let state, title: String
        public let reasons: [String]
        public let hrv, restingHr: Reading
        public let sleepS, yesterdayLoad, yesterdayPercentile: Double?
    }
    public struct Focus: Decodable, Sendable, Identifiable {
        public let id, title, detail: String
        public let source, sourceUrl: String?
    }
    public struct Week: Decodable, Sendable {
        public let start: String
        public let soFar: Double
        public let recentWeek: Double?
        public let mode: String?
        public let low, high: Double?
        public let text: String
        public let longestRunM, runCapM: Double?
    }
    public struct Measure: Decodable, Sendable, Identifiable {
        public let id, title, unit: String
        public let current, usual, lastYear: Double?
        /// better, worse, steady or absent.
        public let trend: String?
    }
    public struct Block: Decodable, Sendable {
        public let start, end: String
        public let usualWeeks, nights: Int
        public let measures: [Measure]
    }
    /// Fractions (0–1) of recorded heart-rate time.
    public struct Intensity: Decodable, Sendable {
        public let days: Int
        public let seconds: Double
        public let easy, moderate, hard: Double?
    }
    public struct Pattern: Decodable, Sendable, Identifiable {
        public let id, title, unit: String
        /// Percent when `unit` is "%", otherwise beats per minute.
        public let difference: Double?
        public let cases, controls: Int
        public let clear: Bool
        /// clear, no_clear_pattern or not_enough_nights.
        public let state: String
    }
    public struct Rebound: Decodable, Sendable, Identifiable {
        public let daysAfter, nights: Int
        public let changePct: Double?
        public var id: Int { daysAfter }
    }
    public struct Patterns: Decodable, Sendable {
        public let days: Int
        public let bigDayLoad: Double?
        public let items: [Pattern]
        public let rebound: [Rebound]
    }
    public struct Source: Decodable, Sendable {
        public let label, url: String
    }

    public let asOf, timezone, version: String
    public let today: Today
    public let focus: [Focus]
    public let week: Week
    public let block: Block
    public let intensity: Intensity
    public let patterns: Patterns
    public let unscoredActivities: Int
    public let sources: [Source]
}

extension APIClient {
    public func insights(asOf: String, timezone: String) async throws -> Insights {
        let result: Insights = try await get("api/insights", query: [
            URLQueryItem(name: "tz", value: timezone), URLQueryItem(name: "as_of", value: asOf)
        ])
        guard result.asOf == asOf else { throw APIError.invalidResponse }
        return result
    }
}
