import Foundation

/// Splits chart points into continuous GPS lines for the map.
///
/// `block` is not used when times are known: it also changes whenever any sensor value comes or
/// goes (for example pace while standing still), which cut visible gaps into an unbroken track.
public enum TrackSections {
    /// Samples at least this far apart in time can be a recording gap.
    static let gapSeconds = 30.0
    /// Positions this close together are joined even across a pause.
    static let joinMeters = 50.0

    public static func split(_ points: [ActivityChartPoint]) -> [[ActivityChartPoint]] {
        let times = points.compactMap(\.elapsedS)
        let steps = zip(times, times.dropFirst()).map { $1 - $0 }.sorted()
        // Long recordings are thinned for display, so normal spacing can exceed 30 seconds.
        let limit = max(gapSeconds, 4 * (steps.isEmpty ? 0 : steps[steps.count / 2]))
        var sections: [[ActivityChartPoint]] = []
        var current: [ActivityChartPoint] = []
        for point in points {
            guard point.latitude != nil, point.longitude != nil else {
                if current.count > 1 { sections.append(current) }
                current = []
                continue
            }
            if let last = current.last, isGap(last, point, limit: limit) {
                if current.count > 1 { sections.append(current) }
                current = []
            }
            current.append(point)
        }
        if current.count > 1 { sections.append(current) }
        return sections
    }

    private static func isGap(_ a: ActivityChartPoint, _ b: ActivityChartPoint, limit: Double) -> Bool {
        guard let start = a.elapsedS, let end = b.elapsedS else { return a.block != b.block }
        return end - start > limit && meters(a, b) > joinMeters
    }

    private static func meters(_ a: ActivityChartPoint, _ b: ActivityChartPoint) -> Double {
        guard let lat1 = a.latitude, let lon1 = a.longitude, let lat2 = b.latitude, let lon2 = b.longitude else { return .infinity }
        let y = (lat2 - lat1) * 111_195
        let x = (lon2 - lon1) * 111_195 * cos((lat1 + lat2) / 2 * .pi / 180)
        return (x * x + y * y).squareRoot()
    }
}
