import SwiftUI
import Charts
import SkritaCore

extension LibraryModel {
    var supportsPower: Bool { !isDemo && snapshot?.library.capabilities.features.contains("power_analysis") == true }

    func power(sport: String?, start: String?, end: String?) async throws -> (PowerCurve, FtpHistory) {
        let current = connectionGeneration
        guard let client = photoClient, supportsPower else { throw APIError.unauthorized }
        let curve = try await client.powerCurve(sport: sport, start: start, end: end)
        let history = try await client.ftpHistory(sport: sport ?? curve.sport)
        guard current == connectionGeneration else { throw APIError.cancelled }
        return (curve, history)
    }
}

func powerDuration(_ seconds: Int) -> String {
    if seconds < 60 { return "\(seconds) s" }
    return seconds < 3600 ? "\((Double(seconds) / 60).formatted()) min" : "\((Double(seconds) / 3600).formatted()) h"
}

func powerWarning(_ code: String) -> String {
    switch code {
    case "missing_ftp_profile": return "Add your FTP in the Skrita web app to see intensity, load and zones."
    case "no_power_zones_for_sport": return "Power zones are available for cycling and running only."
    case "partial_power_coverage": return "Part of this recording has no usable power. Missing power is not counted as zero."
    case "insufficient_power_coverage": return "Too little usable power to calculate load."
    case "unlocated_timer_pauses": return "Pauses could not be located, so load is not calculated."
    case "short_weighted_power": return "Weighted power is less meaningful under 20 minutes."
    case "implausible_power": return "An implausibly high reading was found. This recording is left out of the library power curve."
    default: return code.replacingOccurrences(of: "_", with: " ")
    }
}

/// Best average power on a logarithmic duration axis. Touch and hold reads one duration.
struct PowerCurveChart: View {
    let points: [(seconds: Int, watts: Double)]
    @State private var selection: Double?
    @State private var band = 0
    private var visible: [(seconds: Int, watts: Double)] {
        switch band {
        case 1: return points.filter { $0.seconds <= 60 }
        case 2: return points.filter { (60...1200).contains($0.seconds) }
        case 3: return points.filter { $0.seconds >= 1200 }
        default: return points
        }
    }

    private var selected: (seconds: Int, watts: Double)? {
        guard let selection, selection > 0 else { return nil }
        return visible.min { abs(log(Double($0.seconds) / selection)) < abs(log(Double($1.seconds) / selection)) }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            if (self.points.last?.seconds ?? 0) > 60 {
                Picker("Effort duration", selection: $band) {
                    Text("All").tag(0)
                    Text("≤1m").tag(1)
                    Text("1–20m").tag(2)
                    if (self.points.last?.seconds ?? 0) > 1200 { Text("≥20m").tag(3) }
                }.pickerStyle(.segmented).onChange(of: band) { selection = nil }
            }
            let points = self.visible
            Text(selected.map { "\(powerDuration($0.seconds)) · \(number($0.watts, suffix: "W"))" } ?? "Touch and hold to read a duration")
                .font(.caption).foregroundStyle(.secondary).monospacedDigit()
            Chart {
                ForEach(points, id: \.seconds) { point in
                    LineMark(x: .value("Duration", Double(point.seconds)), y: .value("Power (W)", point.watts))
                        .foregroundStyle(.teal).lineStyle(StrokeStyle(lineWidth: 2))
                }
                if let selected {
                    RuleMark(x: .value("Selected", Double(selected.seconds))).foregroundStyle(.secondary).lineStyle(StrokeStyle(lineWidth: 1))
                    PointMark(x: .value("Duration", Double(selected.seconds)), y: .value("Power (W)", selected.watts)).foregroundStyle(.teal)
                }
            }
            .chartXScale(domain: Double(points.first?.seconds ?? 1)...Double(max(points.last?.seconds ?? 2, (points.first?.seconds ?? 1) + 1)), type: .log)
            .chartXAxis {
                AxisMarks(values: [1.0, 5, 30, 300, 1200, 7200].filter { $0 >= Double(points.first?.seconds ?? 1) && $0 <= Double(points.last?.seconds ?? 2) }) { value in
                    AxisGridLine()
                    AxisValueLabel { if let seconds = value.as(Double.self) { Text(powerDuration(Int(seconds))).fixedSize() } }
                }
            }
            .chartYScale(domain: .automatic(includesZero: true))
            .chartXSelection(value: $selection)
            .frame(height: 190)
            .accessibilityIdentifier("powerCurveChart")
        }
    }
}

/// Activity detail: weighted power, FTP-relative values, zones and the activity's curve.
struct ActivityPowerSection: View {
    let power: ActivityPower

    var body: some View {
        if let result = power.result {
            if result.hasPower {
                Section("Power analysis") {
                    LabeledContent("Weighted power", value: number(result.weightedPowerW, suffix: "W")).accessibilityIdentifier("weightedPower")
                    LabeledContent("Maximum power", value: number(result.maximumPowerW, suffix: "W"))
                    LabeledContent("Work", value: number(result.workJ.map { $0 / 1000 }, suffix: "kJ"))
                    LabeledContent("Intensity", value: result.intensity.map { "\(Int(($0 * 100).rounded()))% of FTP" } ?? "Unknown")
                    LabeledContent("Power load", value: number(result.load, suffix: ""))
                    if let ftp = result.ftpW, let from = result.ftpEffectiveFrom {
                        Text("Uses FTP \(number(ftp, suffix: "W")) from \(from).").font(.caption).foregroundStyle(.secondary)
                    }
                    if !result.zones.isEmpty { zones(result.zones) }
                    if result.curve.count > 1 { PowerCurveChart(points: result.curve.map { ($0.durationS, $0.powerW) }) }
                    if let coverage = result.coverage, coverage < 0.99 {
                        Text("\(Int(coverage * 100))% power coverage").font(.caption).foregroundStyle(.secondary)
                    }
                    ForEach(result.warnings, id: \.self) { Text(powerWarning($0)).font(.caption) }
                }
            }
        } else {
            Section("Power analysis") { Text(power.state == "failed" ? "Power analysis failed on the server" : "Power analysis pending") }
        }
    }

    private func zones(_ zones: [ActivityPower.Zone]) -> some View {
        let longest = max(1, zones.map(\.seconds).max() ?? 1)
        return ForEach(zones) { zone in
            let range = zone.upperW.map { "\(Int(zone.lowerW.rounded()))–\(Int($0.rounded())) W" } ?? "\(Int(zone.lowerW.rounded()))+ W"
            VStack(alignment: .leading, spacing: 4) {
                LabeledContent("Zone \(zone.zone) · \(range)", value: duration(zone.seconds)).font(.caption)
                GeometryReader { space in
                    Capsule().fill(.teal).frame(width: zone.seconds > 0 ? max(4, space.size.width * zone.seconds / longest) : 0)
                }.frame(height: 6).accessibilityHidden(true)
            }
        }
    }
}

/// Training → Power: the library curve, configured FTP and monthly estimates.
struct PowerView: View {
    @EnvironmentObject private var model: LibraryModel
    @State private var sport: String?
    @State private var window = HistoryWindow(span: "all")
    @State private var curve: PowerCurve?
    @State private var history: FtpHistory?
    @State private var error: String?
    @State private var loading = false

    var body: some View {
        List {
            if !model.supportsPower {
                ContentUnavailableView("Power needs a connected library", systemImage: "bolt", description: Text("Connect to an updated Skrita server to see your power curve and FTP history."))
            } else {
                Section {
                    if let sports = curve?.sports, sports.count > 1 {
                        Picker("Sport", selection: Binding(get: { sport ?? curve?.sport ?? "" }, set: { sport = $0 })) {
                            ForEach(sports) { Text("\(sportName($0.sport)) (\($0.count))").tag($0.sport) }
                        }
                    }
                    HistoryWindowControl(window: $window, identifier: "powerRange")
                }
                if let error { Section { Text(error).font(.caption).foregroundStyle(.orange) } }
                if loading && curve == nil { Section { ProgressView("Loading power") } }
                if let curve { curveSection(curve) }
                if let history { ftpSections(history) }
            }
        }
        .navigationTitle("Power")
        .task(id: "\(model.connectionGeneration)|\(sport ?? "")|\(window.key)") { await load() }
    }

    @ViewBuilder private func curveSection(_ data: PowerCurve) -> some View {
        Section {
            if data.points.count > 1 {
                PowerCurveChart(points: data.points.map { ($0.durationS, $0.powerW) })
                ForEach(data.points.filter { [5, 60, 300, 1200, 3600].contains($0.durationS) }) { point in
                    VStack(alignment: .leading, spacing: 2) {
                        LabeledContent(powerDuration(point.durationS), value: number(point.powerW, suffix: "W"))
                        Text("\(model.displayName(id: point.activityId, fallback: point.activityName)) · \(point.date ?? "Date unavailable")").font(.caption).foregroundStyle(.secondary)
                    }
                }
            } else { Text("No power recordings in this range.") }
        } header: { Text("Power curve") } footer: {
            VStack(alignment: .leading) {
                Text("Best average for each duration across \(data.activityCount) activities. Windows never cross a pause or recording gap.")
                if data.excludedActivityCount > 0 { Text("\(data.excludedActivityCount) activities are left out because their power was excluded or looks wrong.") }
                if data.pendingActivityCount > 0 { Text("\(data.pendingActivityCount) activities still need power processing.") }
            }
        }
    }

    @ViewBuilder private func ftpSections(_ data: FtpHistory) -> some View {
        Section {
            if data.configured.isEmpty { Text("No FTP entered yet.") }
            ForEach(data.configured.reversed()) { LabeledContent("From \($0.effectiveFrom)", value: number($0.ftpW, suffix: "W")) }
        } header: { Text("Your FTP") } footer: { Text("Enter FTP in the Skrita web app. Cycling and running are separate.") }
        let start = window.start.map { ActivitySearchQuery.day($0, in: .current) }
        let end = ActivitySearchQuery.day(window.end, in: .current)
        let estimates = data.estimates.filter { estimate in
            (start.map { estimate.date >= $0 } ?? true) && estimate.date <= end
        }
        if !estimates.isEmpty {
            Section {
                ForEach(estimates.reversed()) { estimate in
                    LabeledContent(estimate.month, value: number(estimate.estimatedFtpW, suffix: "W"))
                }
            } header: { Text("Monthly estimates") } footer: {
                Text("95% of the best uninterrupted 20 minutes in each month. A month without a hard effort reads low. Estimates are never applied to your activities.")
            }
        }
    }

    private func load() async {
        guard model.supportsPower else { curve = nil; history = nil; return }
        loading = true; error = nil; curve = nil; history = nil
        do {
            let start = window.start.map { ActivitySearchQuery.day($0, in: .current) }
            let end = ActivitySearchQuery.day(window.end, in: .current)
            let loaded = try await model.power(sport: sport, start: start, end: end)
            guard !Task.isCancelled else { return }
            (curve, history) = loaded
        } catch {
            guard !Task.isCancelled else { return }
            curve = nil; history = nil  // never show another range or sport as this one
            self.error = model.describe(error)
        }
        loading = false
    }
}
