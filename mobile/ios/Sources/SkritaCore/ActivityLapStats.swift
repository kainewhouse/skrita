import Foundation

/// On-demand derived lap values, kept separate from original device totals.
public struct ActivityLapStats: Codable, Sendable {
    public struct Row: Codable, Identifiable, Sendable {
        public var id: Int { ordinal }
        public let ordinal: Int
        public let source: DeviceLap
        public let metrics: [String: Metric]
        public let warnings: [String]
    }
    public let activityId: String
    public let version: String
    public let analysisVersion: String
    public let streamHash: String
    public let metadataRevision: Int
    public let warnings: [String]
    public let laps: [Row]
}
