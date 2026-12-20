import Foundation

public struct SegmentResults: Decodable, Sendable {
    public struct Point: Decodable, Sendable { public let latitude, longitude: Double }
    public struct Effort: Decodable, Identifiable, Sendable {
        public let id, activityId, activityName, start, end: String
        public let elapsedS, distanceM, uncertaintyS: Double
        public let eligible, excluded: Bool
        public let rank: Int?
        public var date: Date? { APIJSON.date(start) }
    }
    public let id, name, sport: String
    public let distanceM: Double
    public let points: [Point]
    public let efforts: [Effort]
}

public struct SegmentEffortAnalysis: Decodable, Sendable {
    public struct Point: Decodable, Identifiable, Sendable {
        public var id: Double { elapsedS }
        public let distanceM, elapsedS, latitude, longitude: Double
        public let altitudeM, speedMps, heartRateBpm, powerW, cadenceRpm: Double?
    }
    public let id: String
    public let averageHeartRateBpm, averagePowerW, averageCadenceRpm, riseM, gradePercent: Double?
    public let points: [Point]
}

extension APIClient {
    public func segmentResults(_ id: String, suggested: Bool) async throws -> SegmentResults {
        try await get("api/segment-results/\(id)", query: [URLQueryItem(name: "suggested", value: String(suggested))])
    }
    public func segmentAnalysis(_ id: String, effort: String, suggested: Bool) async throws -> SegmentEffortAnalysis {
        try await get("api/segment-results/\(id)/efforts/\(effort)", query: [URLQueryItem(name: "suggested", value: String(suggested))])
    }
}

extension SegmentEffortAnalysis {
    public struct ChartSample: Identifiable {
        public let id, block: Int
        public let distance, value: Double
    }
    /// Project both recordings onto the selected attempt's distance, retaining sensor gaps.
    public func plot(length: Double, units: UnitSystem, value: (Point) -> Double?) -> [ChartSample] {
        guard let recorded = points.last?.distanceM, recorded > 0 else { return [] }
        var block = 0
        var samples: [ChartSample] = []
        for (index, point) in points.enumerated() {
            guard let y = value(point), y.isFinite else { block += 1; continue }
            let x = units.distance(point.distanceM / recorded * length)
            samples.append(ChartSample(id: index, block: block, distance: x, value: y))
        }
        return samples
    }
}
