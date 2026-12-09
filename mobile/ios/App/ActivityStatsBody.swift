import SwiftUI
import Charts
import SkritaCore

/// Presentation only: all calculation and missing-data decisions belong to the server.
struct ActivityStatsBody: View {
    let activity: ActivitySummary
    let bundle: ActivityBundle?
    @Binding var selectedDistance: Double?
    @State private var splitUnit = "km"
    @State private var visibleCharts: Set<String> = ["altitude", "pace", "heart"]
    private var analysis: Analysis? { bundle?.detail.analysis ?? activity.analysis }
    private var foot: Bool { ["running", "trail_running", "walking", "hiking", "indoor_running"].contains(activity.sport) }

    var body: some View {
        if let analysis {
            Section("Activity") {
                LazyVGrid(columns: [GridItem(.flexible(), alignment: .leading), GridItem(.flexible(), alignment: .leading)], spacing: 18) {
                    headline("Distance", distance(analysis.metrics["distance_m"]?.value))
                    headline("Elevation gain", number(analysis.metrics["elevation_gain_m"]?.value, suffix: "m"))
                    headline("Calories", number(bundle?.detail.sourceSummary?.caloriesKcal, suffix: "kcal"))
                    headline("Moving time", duration(analysis.metrics["moving_time_s"]?.value))
                    if foot {
                        headline("Moving pace", pace(analysis.metrics["average_moving_pace_s_per_km"]?.value))
                        headline("Minetti GAP", pace(analysis.metrics["average_gap_pace_s_per_km"]?.value))
                    } else {
                        headline("Moving speed", number(analysis.metrics["average_moving_speed_mps"]?.value.map { $0 * 3.6 }, suffix: "km/h"))
                    }
                }.padding(.vertical, 8).accessibilityIdentifier("activityHeadline")
                LabeledContent("Elapsed time", value: duration(analysis.metrics["elapsed_s"]?.value))
                LabeledContent("Timer time", value: duration(analysis.metrics["timer_s"]?.value))
                LabeledContent("Heart rate", value: number(analysis.metrics["average_heart_rate_bpm"]?.value, suffix: "bpm"))
                LabeledContent("Cadence", value: number(analysis.metrics["average_cadence_rpm"]?.value, suffix: "rpm"))
                LabeledContent("Power", value: number(analysis.metrics["average_power_w"]?.value, suffix: "W"))
                LabeledContent("Device elevation gain", value: number(analysis.metrics["device_ascent_m"]?.value, suffix: "m"))
                LabeledContent("Elevation loss", value: number(analysis.metrics["elevation_loss_m"]?.value, suffix: "m"))
                ForEach(["moving_time_s", "elevation_gain_m", "average_gap_pace_s_per_km"], id: \.self) { key in
                    if let coverage = analysis.metrics[key]?.coverage, coverage < 0.99 {
                        Text("\(key == "moving_time_s" ? "Moving time" : key == "elevation_gain_m" ? "Elevation" : "GAP"): \(Int(coverage * 100))% data coverage")
                            .font(.caption).foregroundStyle(.secondary)
                    }
                }
                if foot { Text("GAP uses the Minetti running-cost model. Terrain and technical difficulty are not modeled.").font(.caption).foregroundStyle(.secondary) }
            }
            if let splits = analysis.splits {
                Section("Splits") {
                    Picker("Split distance", selection: $splitUnit) {
                        Text("Kilometers").tag("km"); Text("Miles").tag("mile")
                    }.pickerStyle(.segmented).accessibilityIdentifier("splitUnits")
                    Text("Split · pace · GAP · elevation · heart rate").font(.caption).foregroundStyle(.secondary)
                    ForEach(splits[splitUnit] ?? []) { split in
                        VStack(alignment: .leading, spacing: 4) {
                            HStack {
                                Text("\(split.ordinal)\(split.partial ? "*" : "")").frame(width: 28, alignment: .leading)
                                Text(pace(split.movingPaceSPerKm, miles: splitUnit == "mile"))
                                Spacer()
                                Text(pace(split.gapPaceSPerKm, miles: splitUnit == "mile"))
                                Text(number(split.elevationChangeM, suffix: "m"))
                                Text(number(split.averageHeartRateBpm, suffix: "bpm"))
                            }.font(.caption).monospacedDigit()
                            if split.partial { Text("Partial · \(distance(split.distanceM))").font(.caption2).foregroundStyle(.secondary) }
                            if let coverage = split.gapCoverage, coverage < 0.99 {
                                Text("GAP: \(Int(coverage * 100))% coverage").font(.caption2).foregroundStyle(.secondary)
                            }
                        }
                    }
                    Text("Splits restart after recording gaps or timer pauses. * marks a partial split.").font(.caption).foregroundStyle(.secondary)
                }
            }
            if let charts = bundle?.charts, !charts.points.isEmpty {
                Section("Charts") {
                    Menu("Visible charts") {
                        ForEach(ActivityChartKind.allCases) { kind in
                            Toggle(kind.title, isOn: Binding(get: { visibleCharts.contains(kind.rawValue) }, set: {
                                if $0 { visibleCharts.insert(kind.rawValue) } else { visibleCharts.remove(kind.rawValue) }
                            }))
                        }
                    }
                    ForEach(ActivityChartKind.allCases.filter { visibleCharts.contains($0.rawValue) }) { kind in
                        LinkedActivityChart(points: charts.points, kind: kind, selectedDistance: $selectedDistance)
                    }
                    Text("Touch and hold a chart to inspect the same distance on every chart and the map. Display shows up to 2,000 samples; statistics use the full recording.")
                        .font(.caption).foregroundStyle(.secondary)
                }
            }
            if let laps = bundle?.detail.laps, !laps.isEmpty {
                Section("Device laps") {
                    ForEach(Array(laps.enumerated()), id: \.offset) { index, lap in
                        LabeledContent("Lap \(index + 1)", value: "\(distance(lap.distanceM)) · \(duration(lap.timerS ?? lap.elapsedS))")
                    }
                    Text("Original device distance and timer/elapsed totals. Lap GAP and sensor summaries are not yet calculated.")
                        .font(.caption).foregroundStyle(.secondary)
                }
            }
            if let training = bundle?.training {
                Section("Heart-rate zones") {
                    if let load = training.result {
                        LabeledContent("Heart-rate load", value: number(load.load, suffix: ""))
                        if let coverage = load.coverage, coverage > 0 {
                            LabeledContent("Below zone 1", value: duration(load.belowZoneSeconds))
                            ForEach(Array(load.zoneSeconds.enumerated()), id: \.offset) { index, seconds in
                                LabeledContent("Zone \(index + 1)", value: duration(seconds))
                            }
                        } else { Text("No usable heart-rate zones. Configure a dated heart-rate profile on the server and check the recording.").font(.caption) }
                        if let coverage = load.coverage { Text("\(Int(coverage * 100))% heart-rate coverage").font(.caption).foregroundStyle(.secondary) }
                        ForEach(load.warnings, id: \.self) { Text($0.replacingOccurrences(of: "_", with: " ")).font(.caption) }
                    } else { Text("Training calculation pending") }
                }
            }
            if !analysis.warnings.isEmpty {
                Section("Data quality") {
                    ForEach(analysis.warnings, id: \.self) { Text($0.replacingOccurrences(of: "_", with: " ")).font(.caption) }
                }
            }
        } else { Text("The server has not finished processing this activity.") }
    }

    private func headline(_ label: String, _ value: String) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(label).font(.caption).foregroundStyle(.secondary)
            Text(value).font(.title3).bold().monospacedDigit()
        }
    }
}

private enum ActivityChartKind: String, CaseIterable, Identifiable {
    case altitude, pace, gap, heart, cadence, power
    var id: String { rawValue }
    var title: String {
        switch self {
        case .altitude: return "Elevation (m)"
        case .pace: return "Pace (min/km)"
        case .gap: return "Minetti GAP (min/km)"
        case .heart: return "Heart rate (bpm)"
        case .cadence: return "Cadence (rpm)"
        case .power: return "Power (W)"
        }
    }
    func value(_ p: ActivityChartPoint) -> Double? {
        switch self {
        case .altitude: return p.altitudeM
        case .pace: return p.paceSPerKm.map { $0 / 60 }
        case .gap: return p.gapPaceSPerKm.map { $0 / 60 }
        case .heart: return p.heartRateBpm
        case .cadence: return p.cadenceRpm
        case .power: return p.powerW
        }
    }
}

private struct LinkedActivityChart: View {
    let points: [ActivityChartPoint]
    let kind: ActivityChartKind
    @Binding var selectedDistance: Double?
    private var selected: ActivityChartPoint? {
        guard let selectedDistance else { return nil }
        return points.filter { $0.distanceM != nil }.min { abs($0.distanceM! / 1000 - selectedDistance) < abs($1.distanceM! / 1000 - selectedDistance) }
    }
    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack {
                Text(kind.title).font(.subheadline).bold()
                Spacer()
                if let selected { Text(number(kind.value(selected), suffix: "")).font(.caption).monospacedDigit() }
            }
            if points.contains(where: { $0.distanceM != nil && kind.value($0) != nil }) {
                Chart(points) { point in
                    if let x = point.distanceM, let y = kind.value(point) {
                        LineMark(x: .value("Distance (km)", x / 1000), y: .value(kind.title, y), series: .value("Continuity", point.block))
                            .foregroundStyle(.teal)
                    }
                    if let selectedDistance, point.id == points.first?.id {
                        RuleMark(x: .value("Selected distance", selectedDistance)).foregroundStyle(.secondary)
                    }
                }
                .chartXScale(domain: 0...max(0.001, (points.last?.distanceM ?? 0) / 1000))
                .chartXSelection(value: $selectedDistance)
                .frame(height: 130).accessibilityIdentifier("activityChart_\(kind.rawValue)")
            } else { Text("No recorded data").font(.caption).foregroundStyle(.secondary) }
        }.padding(.vertical, 4)
    }
}

func pace(_ secondsPerKm: Double?, miles: Bool = false) -> String {
    guard let secondsPerKm, secondsPerKm.isFinite, secondsPerKm > 0 else { return "—" }
    let seconds = Int((secondsPerKm * (miles ? 1.609344 : 1)).rounded())
    return String(format: "%d:%02d /%@", seconds / 60, seconds % 60, miles ? "mi" : "km")
}
