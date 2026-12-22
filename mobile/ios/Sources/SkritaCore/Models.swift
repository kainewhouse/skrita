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
    public let splits: [String: [DistanceSplit]]?
}

public struct ActivitySummary: Codable, Identifiable, Sendable {
    public let id: String
    public fileprivate(set) var name: String
    public let sport: String
    public var displaySport: String? = nil
    public var presentationSport: String { displaySport ?? sport }
    public var automaticTitle: String? = nil
    public fileprivate(set) var nameOverridden: Bool? = nil
    public var presentationName: String {
        nameOverridden == false ? automaticTitle ?? name : name
    }
    public let start: String?
    public let end: String?
    public let analysis: Analysis?
    /// Current-library records held by this activity's best efforts (absent on older
    /// servers and caches). Not achievements as of the activity date.
    public let prCount: Int?
    /// Attached photos and the first (cover) photo's ID (absent on older servers and caches).
    public let photoCount: Int?
    public let coverPhotoId: String?

    public var startDate: Date? { start.flatMap(APIJSON.date) }
}

public struct PersonalRecord: Codable, Identifiable, Sendable {
    public let id: String
    public let activityId: String
    public fileprivate(set) var name: String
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
    public fileprivate(set) var activities: [ActivitySummary]
    public fileprivate(set) var records: [PersonalRecord]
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
    public fileprivate(set) var library: WireLibrary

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

    private static let demoActivities = Result {
        guard let url = Bundle.module.url(forResource: "demo-details", withExtension: "json") else { throw APIError.invalidResponse }
        return try decoder().decode([String: ActivityBundle].self, from: Data(contentsOf: url))
    }

    public static func demoActivity(_ id: String) throws -> ActivityBundle {
        guard let detail = try demoActivities.get()[id] else { throw APIError.invalidResponse }
        return detail
    }

    public static func demo() throws -> LibrarySnapshot {
        guard let url = Bundle.module.url(forResource: "demo-library", withExtension: "json") else {
            throw APIError.invalidResponse
        }
        let wire = try decoder().decode(WireLibrary.self, from: Data(contentsOf: url))
        return LibrarySnapshot(endpoint: "demo", library: wire)
    }
}

public struct DistanceSplit: Codable, Identifiable, Sendable {
    public var id: Int { ordinal }
    public let ordinal: Int
    public let block: Int
    public let distanceM: Double
    public let elapsedS: Double
    public let movingTimeS: Double
    public let movingPaceSPerKm: Double?
    public let gapPaceSPerKm: Double?
    public let gapCoverage: Double?
    public let elevationChangeM: Double?
    public let averageHeartRateBpm: Double?
    public let averageCadenceRpm: Double?
    public let partial: Bool
}

public struct DeviceLap: Codable, Sendable {
    public let start: String?
    public let end: String?
    public let distanceM: Double?
    public let elapsedS: Double?
    public let timerS: Double?
}

public struct DeviceSummary: Codable, Sendable {
    public let caloriesKcal: Double?
}

public struct ActivityDetail: Codable, Sendable {
    public let id: String
    public let automaticTitle: String?
    public let nameOverridden: Bool?
    public let analysis: Analysis?
    public let laps: [DeviceLap]
    public let sourceFormat: String
    public let sourceSummary: DeviceSummary?
    public let displaySport: String?
    public let garmin: GarminSource?
    public let terrain: TerrainSummary?
}

public struct ActivityChartPoint: Codable, Identifiable, Sendable {
    public var id: Int { sampleIndex }
    public let sampleIndex: Int
    public let block: Int
    public let elapsedS: Double?
    public let distanceM: Double?
    public let altitudeM: Double?
    public let speedMps: Double?
    public let paceSPerKm: Double?
    public let gapPaceSPerKm: Double?
    public let heartRateBpm: Double?
    public let cadenceRpm: Double?
    public let powerW: Double?
    public let latitude: Double?
    public let longitude: Double?
}

public struct ActivityCharts: Codable, Sendable {
    public let streamHash: String?
    public let sport: String?
    public let analysisVersion: String
    public let axis: String
    public let totalSamples: Int
    public let points: [ActivityChartPoint]
    public let warnings: [String]
}

public struct ActivityTraining: Codable, Sendable {
    public struct Load: Codable, Sendable {
        public let load: Double?
        public let zoneSeconds: [Double]
        public let belowZoneSeconds: Double
        public let coverage: Double?
        public let warnings: [String]
    }
    public let state: String
    public let result: Load?
}

public struct ActivityContext: Codable, Sendable {
    public struct BestEffort: Codable, Identifiable, Sendable {
        public let id: String
        public let kind: String
        public let target: Double
        public let value: Double
        public let start: String
        public let end: String
        public let eligible: Int
        public let excluded: Int
        public let method: String
        public let analysisVersion: String
        public let rank: Int?
        public let rankedCount: Int
    }
    public struct SegmentEffort: Codable, Identifiable, Sendable {
        public let id: String
        public let segmentId: String
        public let segmentName: String
        public let segmentVersion: Int
        public let elapsedS: Double
        public let distanceM: Double
        public let start: String
        public let end: String
        public let uncertaintyS: Double
        public let eligible: Int
        public let excluded: Int
        public let rank: Int?
        public let rankedCount: Int
    }
    public struct Route: Codable, Identifiable, Sendable {
        public let id: String
        public let name: String
        public let activityCount: Int
        public let methodVersion: String
        public let activities: [ActivitySummary]
        public let truncated: Bool
    }
    public let activityId: String
    public let bestEfforts: [BestEffort]
    public let bestEffortTotal: Int
    public let segmentEfforts: [SegmentEffort]
    public let segmentEffortTotal: Int
    public struct SuggestionHit: Codable, Identifiable, Sendable {
        public let id, segmentId, segmentName, start: String
        public let elapsedS, distanceM: Double
        public let riseM: Double?
        public let rank, rankedCount: Int
    }
    public let suggestedSegments: [SuggestionHit]?
    public let suggestedSegmentTotal: Int?
    public let suggestionsStale: Bool?
    public let route: Route?
}

public struct ActivityBundle: Codable, Sendable {
    public let detail: ActivityDetail
    public let charts: ActivityCharts?
    public let training: ActivityTraining?
    public let context: ActivityContext?
    public let lapStats: ActivityLapStats?
    public let power: ActivityPower?
    public let pace: ActivityPace?

    public init(detail: ActivityDetail, charts: ActivityCharts?, training: ActivityTraining?, context: ActivityContext? = nil, lapStats: ActivityLapStats? = nil, power: ActivityPower? = nil, pace: ActivityPace? = nil) {
        self.detail = detail; self.charts = charts; self.training = training; self.context = context
        self.lapStats = lapStats; self.power = power; self.pace = pace
    }
}

public struct ActivityPreview: Codable, Sendable {
    public struct Point: Codable, Identifiable, Sendable {
        public var id: Int { sampleIndex }
        public let sampleIndex: Int
        public let block: Int
        public let latitude: Double
        public let longitude: Double
        public init(sampleIndex: Int, block: Int, latitude: Double, longitude: Double) {
            self.sampleIndex = sampleIndex; self.block = block
            self.latitude = latitude; self.longitude = longitude
        }
    }
    public let activityId: String
    public let previewVersion: String
    public let streamHash: String
    public let metadataRevision: Int
    public let totalSamples: Int
    public let points: [Point]
    public let truncated: Bool
    public init(activityId: String, previewVersion: String, streamHash: String, metadataRevision: Int,
                totalSamples: Int, points: [Point], truncated: Bool) {
        self.activityId = activityId; self.previewVersion = previewVersion; self.streamHash = streamHash
        self.metadataRevision = metadataRevision; self.totalSamples = totalSamples
        self.points = points; self.truncated = truncated
    }
}

public struct ActivityMetadata: Decodable, Sendable {
    public struct Values: Decodable, Sendable {
        public let name: String?
        public let sport: String?
    }
    public let id: String
    public let revision: Int
    public let source: Values
    public let overrides: Values
    public let effective: Values
}

extension ActivitySummary {
    public func displaying(_ title: String, custom: Bool = true) -> Self {
        var copy = self
        copy.name = title
        copy.nameOverridden = custom
        return copy
    }
}

extension LibrarySnapshot {
    /// A successful PATCH updates only the labels we already have. The rest
    /// of the snapshot is still as old as savedAt, including any truncation.
    public func displaying(_ title: String, for id: String, custom: Bool = true) -> Self {
        var copy = self
        if let index = library.activities.firstIndex(where: { $0.id == id }) {
            copy.library.activities[index] = library.activities[index].displaying(title, custom: custom)
        }
        for index in library.records.indices where library.records[index].activityId == id {
            copy.library.records[index].name = title
        }
        return copy
    }
}
