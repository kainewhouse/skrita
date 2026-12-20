import Foundation

/// Display units only: the server, stored values and exports stay metric.
public enum UnitSystem: String, CaseIterable, Identifiable, Sendable {
    case imperial, metric

    public static let defaultsKey = "unitSystem"
    public static let metersPerMile = 1609.344
    public static let metersPerFoot = 0.3048

    /// Imperial unless the owner chose metric.
    public static func saved(in defaults: UserDefaults = .standard) -> UnitSystem {
        defaults.string(forKey: defaultsKey).flatMap(UnitSystem.init(rawValue:)) ?? .imperial
    }

    public var id: String { rawValue }
    public var distanceUnit: String { self == .imperial ? "mi" : "km" }
    public var elevationUnit: String { self == .imperial ? "ft" : "m" }
    public var speedUnit: String { self == .imperial ? "mph" : "km/h" }
    /// Key of the server's split list for this system.
    public var splitKey: String { self == .imperial ? "mile" : "km" }
    private var metersPerDistance: Double { self == .imperial ? Self.metersPerMile : 1000 }

    public func distance(_ meters: Double) -> Double { meters / metersPerDistance }
    public func elevation(_ meters: Double) -> Double { self == .imperial ? meters / Self.metersPerFoot : meters }
    public func speed(_ metersPerSecond: Double) -> Double { metersPerSecond * 3600 / metersPerDistance }
    public func paceSeconds(_ secondsPerKm: Double) -> Double { secondsPerKm * metersPerDistance / 1000 }

    public func distanceText(_ meters: Double?, digits: Int = 2) -> String {
        guard let meters, meters.isFinite else { return "Unknown" }
        return String(format: "%.\(digits)f %@", distance(meters), distanceUnit)
    }

    public func elevationText(_ meters: Double?) -> String {
        guard let meters, meters.isFinite else { return "Unknown" }
        return String(format: "%.0f %@", elevation(meters), elevationUnit)
    }

    public func speedText(_ metersPerSecond: Double?) -> String {
        guard let metersPerSecond, metersPerSecond.isFinite else { return "Unknown" }
        return String(format: "%.0f %@", speed(metersPerSecond), speedUnit)
    }

    public func paceText(_ secondsPerKm: Double?) -> String {
        guard let secondsPerKm, secondsPerKm.isFinite, secondsPerKm > 0 else { return "—" }
        let seconds = Int(paceSeconds(secondsPerKm).rounded())
        return String(format: "%d:%02d /%@", seconds / 60, seconds % 60, distanceUnit)
    }

    /// Best-effort targets keep their usual names (400 m, 1 mi, 5 km, marathon) in both systems.
    public func targetText(_ meters: Double) -> String {
        if abs(meters - 21097.5) < 1 { return "Half marathon" }
        if abs(meters - 42195) < 1 { return "Marathon" }
        if abs(meters - 400) < 1 { return "400 m" }
        for (unit, name) in [(1000.0, "km"), (Self.metersPerMile, "mi")] {
            let count = (meters / unit).rounded()
            if count >= 1, abs(meters - count * unit) < 1 { return "\(Int(count)) \(name)" }
        }
        return distanceText(meters)
    }
}

extension UnitSystem {
    /// Bounds of the plotted samples, with room for a line even on a flat track.
    public func elevationDomain(_ meters: [Double]) -> ClosedRange<Double>? {
        let valid = meters.filter(\.isFinite)
        guard let low = valid.min(), let high = valid.max() else { return nil }
        let padding = max(1, (high - low) * 0.08)
        return elevation(low - padding)...elevation(high + padding)
    }
}

/// Presentation choices only. Treat downhill climbing and descent separately
/// since the recordings can include lifts as well as runs.
public struct SportDisplay: Sendable {
    public let sport: String
    public init(_ sport: String) { self.sport = sport }
    public var usesPace: Bool { ["running", "trail_running", "walking", "hiking", "indoor_running"].contains(sport) }
    public var downhill: Bool { ["alpine_skiing", "resort_skiing", "snowboarding"].contains(sport) }
    public var bike: Bool { sport.contains("cycling") || ["mountain_biking", "road_biking"].contains(sport) }
    public var defaultCharts: Set<String> {
        var result: Set<String> = ["altitude", usesPace ? "pace" : "speed", "heart"]
        if bike { result.insert("power") }
        if ["cross_country_skiing", "skate_skiing"].contains(sport) { result.insert("cadence") }
        return result
    }
}

extension UnitSystem {
    /// Unit conversion for an already-calculated moving split or lap, never a chart sample.
    public func speedFromPace(_ secondsPerKm: Double?) -> String {
        guard let secondsPerKm, secondsPerKm > 0, secondsPerKm.isFinite else { return "—" }
        return speedText(1000 / secondsPerKm)
    }
}
