import Foundation

public struct Capabilities: Codable, Sendable {
    public let apiVersion: Int
    public let libraryId: String
    public let authenticationRequired: Bool
    public let features: [String]
    public let garminSync: Bool
    /// Track export formats the server offers (absent on older servers).
    public let exportFormats: [String]?
}

/// One map point of an activity track.
public struct TrackCoordinate: Sendable, Hashable {
    public let latitude: Double
    public let longitude: Double
    public init(latitude: Double, longitude: Double) { self.latitude = latitude; self.longitude = longitude }
}

/// A downloaded export: file bytes and the server's suggested file name.
public struct ExportedFile: Sendable {
    public let data: Data
    public let filename: String
}

public struct Metric: Codable, Sendable {
    public let value: Double?
    public let unit: String
    public let method: String
    public let coverage: Double?
}

public struct Analysis: Codable, Sendable {
    public let version: String
    public let metrics: [String: Metric]
    public let warnings: [String]
}

public struct ActivitySummary: Codable, Identifiable, Sendable {
    public let id: String
    public let name: String
    public let sport: String
    public let start: String?
    public let end: String?
    public let analysis: Analysis?

    public var startDate: Date? { start.flatMap(APIJSON.date) }
}

public struct PersonalRecord: Codable, Identifiable, Sendable {
    public let id: String
    public let activityId: String
    public let name: String
    public let sport: String
    public let kind: String
    public let target: Double
    public let value: Double
    public let start: String
}

public struct SegmentSummary: Codable, Identifiable, Sendable {
    public let id: String
    public let name: String
    public let sport: String
    public let currentVersion: Int
    public let distanceM: Double
}

public struct SegmentEffort: Codable, Identifiable, Sendable {
    public let id: String
    public let activityId: String
    public let activityName: String
    public let elapsedS: Double
    public let uncertaintyS: Double
    public let eligible: Int
    public let excluded: Int
    public let start: String
}

public struct ServerStatus: Codable, Sendable {
    public struct Garmin: Codable, Sendable {
        public let state: String
        public let reason: String?
        public let lastSuccess: String?
        public let lastError: String?
    }
    public let activities: Int
    public let pendingAnalysis: Int
    public let jobs: [String: Int]
    public let garmin: Garmin
}

public struct WireLibrary: Codable, Sendable {
    public let capabilities: Capabilities
    public let activities: [ActivitySummary]
    public let records: [PersonalRecord]
    public let segments: [SegmentSummary]
    public let status: ServerStatus
    public let training: TrainingSeries?

    public init(capabilities: Capabilities, activities: [ActivitySummary], records: [PersonalRecord],
                segments: [SegmentSummary], status: ServerStatus, training: TrainingSeries? = nil) {
        self.capabilities = capabilities
        self.activities = activities
        self.records = records
        self.segments = segments
        self.status = status
        self.training = training
    }
}

public struct TrainingDay: Codable, Identifiable, Sendable {
    public var id: String { date }
    public let date: String
    public let load: Double?
    public let knownLoad: Double
    public let activityCount: Int
    public let incompleteActivityCount: Int
    public let fitness: Double?
    public let fatigue: Double?
    public let form: Double?
    public let flags: [String]
}

public struct TrainingSeries: Codable, Sendable {
    public let method: String
    public let version: String
    public let timezone: String
    public let settingsRevision: Int
    public let pendingActivityCount: Int
    public let fitnessDays: Double
    public let fatigueDays: Double
    public let days: [TrainingDay]
}

struct TrainingConfiguration: Decodable {
    struct Plan: Decodable { let timezone: String }
    let plan: Plan
}

public struct LibrarySnapshot: Codable, Sendable {
    public let schemaVersion: Int
    public let endpoint: String
    public let savedAt: Date
    public let truncated: Bool
    public let library: WireLibrary

    public init(endpoint: String, library: WireLibrary, truncated: Bool = false, savedAt: Date = Date()) {
        self.schemaVersion = 1
        self.endpoint = endpoint
        self.savedAt = savedAt
        self.library = library
        self.truncated = truncated
    }
}

public enum APIJSON {
    public static func decoder() -> JSONDecoder {
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        return decoder
    }

    public static func date(_ text: String) -> Date? {
        let formatter = ISO8601DateFormatter()
        formatter.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        if let date = formatter.date(from: text) { return date }
        formatter.formatOptions = [.withInternetDateTime]
        return formatter.date(from: text)
    }

    public static func demo() throws -> LibrarySnapshot {
        guard let url = Bundle.module.url(forResource: "demo-library", withExtension: "json") else {
            throw APIError.invalidResponse
        }
        let wire = try decoder().decode(WireLibrary.self, from: Data(contentsOf: url))
        return LibrarySnapshot(endpoint: "demo", library: wire)
    }
}
