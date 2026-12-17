import SwiftUI
import SkritaCore

extension LibraryModel {
    var supportsPace: Bool { !isDemo && snapshot?.library.capabilities.features.contains("pace_analysis") == true }

    func racePredictions() async throws -> RacePredictions {
        let current = connectionGeneration
        guard let client = photoClient, supportsPace else { throw APIError.unauthorized }
        let result = try await client.racePredictions()
        guard current == connectionGeneration else { throw APIError.cancelled }
        return result
    }
}

private func clock(_ seconds: Double) -> String {
    let total = Int(seconds.rounded())
    return total >= 3600 ? String(format: "%d:%02d:%02d", total / 3600, total % 3600 / 60, total % 60)
        : String(format: "%d:%02d", total / 60, total % 60)
}

private func thresholdText(_ threshold: PaceThreshold, _ units: UnitSystem) -> String {
    let pace = units.paceText(threshold.thresholdSPerKm)
    if threshold.isEstimate, let source = threshold.source {
        return "Threshold pace \(pace), estimated from \(units.targetText(source.distanceM)) on \(source.date)."
    }
    return "Threshold pace \(pace), set from \(threshold.effectiveFrom ?? "an unknown date")."
}

private func paceWarning(_ code: String) -> String? {
    switch code {
    case "missing_threshold_pace": return "No threshold pace yet: no steady run of about 15 minutes or more in the 90 days before this one."
    case "no_elevation_data": return "This run has no altitude, so hills are not adjusted for."
    case "partial_pace_coverage": return "Part of this run has no usable pace."
    case "implausible_pace": return "This recording contains impossible speeds and is left out of predictions."
    case "invalid_time": return "This recording's timestamps are out of order, so pace zones are not calculated."
    default: return nil
    }
}

/// Activity detail: time in grade-adjusted pace zones.
struct ActivityPaceSection: View {
    let pace: ActivityPace
    @AppStorage(UnitSystem.defaultsKey) private var units: UnitSystem = .imperial

    var body: some View {
        if let result = pace.result, !result.warnings.contains("no_distance_data") {
            Section("Pace zones") {
                if !result.zones.isEmpty {
                    let longest = max(1, result.zones.compactMap(\.seconds).max() ?? 1, result.steepS)
                    ForEach(result.zones) { zone in
                        bar("Zone \(zone.zone) · \(zone.rangeText(units))", zone.seconds ?? 0, longest)
                    }
                    if result.steepS > 0 { bar("Steep climbing", result.steepS, longest) }
                }
                if let threshold = result.threshold {
                    Text("\(thresholdText(threshold, units)) Paces are adjusted for hills. Climbs steeper than about 8% are listed apart.")
                        .font(.caption).foregroundStyle(.secondary)
                }
                ForEach(result.warnings.compactMap(paceWarning), id: \.self) { Text($0).font(.caption) }
            }.accessibilityIdentifier("paceZones")
        } else if pace.state == "pending" || pace.state == "failed" {
            Section("Pace zones") { Text(pace.state == "failed" ? "Pace analysis failed on the server" : "Pace analysis pending") }
        }
    }

    private func bar(_ label: String, _ seconds: Double, _ longest: Double) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            LabeledContent(label, value: duration(seconds)).font(.caption)
            GeometryReader { space in
                Capsule().fill(.teal).frame(width: seconds > 0 ? max(4, space.size.width * seconds / longest) : 0)
            }.frame(height: 6).accessibilityHidden(true)
        }
    }
}

/// Training → Pace: race predictions and today's pace zones.
struct PaceView: View {
    @EnvironmentObject private var model: LibraryModel
    @AppStorage(UnitSystem.defaultsKey) private var units: UnitSystem = .imperial
    @State private var data: RacePredictions?
    @State private var error: String?

    var body: some View {
        List {
            if !model.supportsPace {
                ContentUnavailableView("Pace needs a connected library", systemImage: "figure.run", description: Text("Connect to an updated Skrita server to see race predictions and pace zones."))
            } else if let data {
                predictions(data)
                zones(data)
            } else if let error {
                Section { Text(error).font(.caption).foregroundStyle(.orange) }
            } else {
                Section { ProgressView("Loading pace") }
            }
        }
        .navigationTitle("Pace")
        .task(id: model.connectionGeneration) { await load() }
        .refreshable { await load() }
    }

    private func predictions(_ data: RacePredictions) -> some View {
        Section {
            ForEach(data.predictions) { item in
                VStack(alignment: .leading, spacing: 2) {
                    LabeledContent(units.targetText(item.distanceM), value: item.seconds.map(clock) ?? "Not enough runs")
                    if let source = item.source {
                        Text("\(units.paceText(item.paceSPerKm)) · from \(units.targetText(source.distanceM)) in \(clock(source.seconds)), \(source.date)")
                            .font(.caption).foregroundStyle(.secondary)
                    }
                }
            }
        } header: { Text("Race predictions") } footer: {
            VStack(alignment: .leading) {
                Text("For a flat road, from the last \(data.days) days (\(data.activityCount) runs). Training runs are rarely all-out, so you may be faster over short distances. A marathon also needs long-run endurance, which this does not measure.")
                if data.excludedActivityCount > 0 { Text("\(data.excludedActivityCount) runs are left out because they were excluded or contain impossible speeds.") }
                if data.pendingActivityCount > 0 { Text("\(data.pendingActivityCount) runs still need processing.") }
            }
        }.accessibilityIdentifier("racePredictions")
    }

    private func zones(_ data: RacePredictions) -> some View {
        Section {
            if data.zones.isEmpty { Text("No threshold pace yet.") }
            ForEach(data.zones) { LabeledContent("Zone \($0.zone)", value: $0.rangeText(units)) }
        } header: { Text("Your pace zones") } footer: {
            if let threshold = data.threshold {
                Text("\(thresholdText(threshold, units)) That is the pace you could hold for an hour. Enter a tested one in the Skrita web app.")
            }
        }
    }

    private func load() async {
        guard model.supportsPace else { data = nil; return }
        error = nil
        do {
            let loaded = try await model.racePredictions()
            guard !Task.isCancelled else { return }
            data = loaded
        } catch {
            guard !Task.isCancelled else { return }
            data = nil
            self.error = model.describe(error)
        }
    }
}
