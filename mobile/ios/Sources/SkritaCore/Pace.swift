import Foundation

/// Threshold pace: entered by the owner, or estimated from the last 90 days of runs.
public struct PaceThreshold: Codable, Sendable {
    public let thresholdSPerKm: Double
    public let method: String
    public let effectiveFrom: String?
    public let source: PaceSource?
    public var isEstimate: Bool { method == "estimated" }
}

/// The run an estimate or prediction rests on. Distances are flat-equivalent.
public struct PaceSource: Codable, Sendable {
    public let distanceM: Double
    public let seconds: Double
    public let activityId: String
    public let activityName: String
    public let date: String
}

public struct PaceZone: Codable, Identifiable, Sendable {
    public var id: Int { zone }
    public let zone: Int
    public let slowestSPerKm: Double?
    public let fastestSPerKm: Double?
    public let seconds: Double?

    public func rangeText(_ units: UnitSystem) -> String {
        switch (slowestSPerKm, fastestSPerKm) {
        case let (slowest?, fastest?):
            // "9:10–8:30 /mi": the unit is written once.
            return "\(units.paceText(slowest).split(separator: " ").first ?? "")–\(units.paceText(fastest))"
        case let (nil, fastest?): return "slower than \(units.paceText(fastest))"
        case let (slowest?, nil): return "faster than \(units.paceText(slowest))"
        default: return "Unknown"
        }
    }
}

/// One run's grade-adjusted pace zones (capability `pace_analysis`).
public struct ActivityPace: Codable, Sendable {
    public struct Result: Codable, Sendable {
        public let basis: String
        public let coverage: Double?
        public let steepS: Double
        public let threshold: PaceThreshold?
        public let zones: [PaceZone]
        public let warnings: [String]
    }
    public let state: String
    public let result: Result?
}

/// Race times that recent runs support, and the zones that apply today.
public struct RacePredictions: Codable, Sendable {
    public struct Prediction: Codable, Identifiable, Sendable {
        public var id: Double { distanceM }
        public let distanceM: Double
        public let seconds: Double?
        public let paceSPerKm: Double?
        public let source: PaceSource?
    }
    public let asOf: String
    public let days: Int
    public let activityCount: Int
    public let excludedActivityCount: Int
    public let pendingActivityCount: Int
    public let predictions: [Prediction]
    public let threshold: PaceThreshold?
    public let zones: [PaceZone]
}

extension APIClient {
    public func activityPace(_ id: String) async throws -> ActivityPace {
        try await get("api/activities/\(id)/pace")
    }

    public func racePredictions(timezone: String = TimeZone.current.identifier) async throws -> RacePredictions {
        try await get("api/pace/predictions", query: [URLQueryItem(name: "tz", value: timezone)])
    }
}
