import SwiftUI
import Charts
import SkritaCore

/// Presentation only: all calculation and missing-data decisions belong to the server.
struct ActivityStatsBody: View {
    let activity: ActivitySummary
    let bundle: ActivityBundle?
    @Binding var selectedDistance: Double?
    @State private var splitUnit = UnitSystem.saved().splitKey
    @State private var visibleCharts: Set<String> = ["altitude", "pace", "heart"]
    private var analysis: Analysis? { bundle?.detail.analysis ?? activity.analysis }
    private var foot: Bool { ["running", "trail_running", "walking", "hiking", "indoor_running"].contains(activity.sport) }

    var body: some View {
        if let analysis {
            Section("Activity") {
                LazyVGrid(columns: [GridItem(.flexible(), alignment: .leading), GridItem(.flexible(), alignment: .leading)], spacing: 18) {
                    headline("Distance", distance(analysis.metrics["distance_m"]?.value))
                    headline("Elevation gain", elevation(analysis.metrics["elevation_gain_m"]?.value))
                    headline("Calories", number(bundle?.detail.sourceSummary?.caloriesKcal, suffix: "kcal"))
                    headline("Moving time", duration(analysis.metrics["moving_time_s"]?.value))
                    if foot {
                        headline("Moving pace", pace(analysis.metrics["average_moving_pace_s_per_km"]?.value))
                        headline("Minetti GAP", pace(analysis.metrics["average_gap_pace_s_per_km"]?.value))
                    } else {
                        headline("Moving speed", speed(analysis.metrics["average_moving_speed_mps"]?.value))
                    }
                }.padding(.vertical, 8).accessibilityIdentifier("activityHeadline")
                LabeledContent("Elapsed time", value: duration(analysis.metrics["elapsed_s"]?.value))
                LabeledContent("Timer time", value: duration(analysis.metrics["timer_s"]?.value))
                LabeledContent("Heart rate", value: number(analysis.metrics["average_heart_rate_bpm"]?.value, suffix: "bpm"))
                LabeledContent("Cadence", value: number(analysis.metrics["average_cadence_rpm"]?.value, suffix: "rpm"))
                LabeledContent("Power", value: number(analysis.metrics["average_power_w"]?.value, suffix: "W"))
                LabeledContent("Device elevation gain", value: elevation(analysis.metrics["device_ascent_m"]?.value))
                LabeledContent("Elevation loss", value: elevation(analysis.metrics["elevation_loss_m"]?.value))
                ForEach(["moving_time_s", "elevation_gain_m", "average_gap_pace_s_per_km"], id: \.self) { key in
                    if (key != "average_gap_pace_s_per_km" || foot), let coverage = analysis.metrics[key]?.coverage, coverage < 0.99 {
                        Text("\(key == "moving_time_s" ? "Moving time" : key == "elevation_gain_m" ? "Elevation" : "GAP"): \(Int(coverage * 100))% data coverage")
                            .font(.caption).foregroundStyle(.secondary)
                    }
                }
                if foot { Text("GAP uses the Minetti running-cost model. Terrain and technical difficulty are not modeled.").font(.caption).foregroundStyle(.secondary) }
            }
            if let context = bundle?.context { ActivityContextSections(context: context, activityId: activity.id) }
            if let splits = analysis.splits {
                Section("Splits") {
                    Picker("Split distance", selection: $splitUnit) {
                        Text("Miles").tag("mile"); Text("Kilometers").tag("km")
                    }.pickerStyle(.segmented).accessibilityIdentifier("splitUnits")
                    Text("Split · pace · GAP · elevation · heart rate").font(.caption).foregroundStyle(.secondary)
                    ForEach(splits[splitUnit] ?? []) { split in
                        VStack(alignment: .leading, spacing: 4) {
                            HStack {
                                Text("\(split.ordinal)\(split.partial ? "*" : "")").frame(width: 28, alignment: .leading)
                                Text(pace(split.movingPaceSPerKm, units: splitUnit == "mile" ? .imperial : .metric))
                                Spacer()
                                Text(pace(split.gapPaceSPerKm, units: splitUnit == "mile" ? .imperial : .metric))
                                Text(elevation(split.elevationChangeM))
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
                        DisclosureGroup("Lap \(index + 1) · \(distance(lap.distanceM)) · \(duration(lap.timerS ?? lap.elapsedS))") {
                            LabeledContent("Device distance", value: distance(lap.distanceM))
                            LabeledContent("Device timer", value: duration(lap.timerS))
                            LabeledContent("Device elapsed", value: duration(lap.elapsedS))
                            if let row = bundle?.lapStats?.laps.first(where: { $0.ordinal == index + 1 }) {
                                LabeledContent("Recorded moving time", value: duration(row.metrics["moving_time_s"]?.value))
                                LabeledContent("Recorded distance", value: distance(row.metrics["distance_m"]?.value))
                                LabeledContent("Moving pace", value: pace(row.metrics["average_moving_pace_s_per_km"]?.value))
                                if foot { LabeledContent("Minetti GAP", value: pace(row.metrics["average_gap_pace_s_per_km"]?.value)) }
                                ForEach(["average_heart_rate_bpm", "average_cadence_rpm", "average_power_w"], id: \.self) { key in
                                    let label = key == "average_heart_rate_bpm" ? "Heart rate" : key == "average_cadence_rpm" ? "Cadence" : "Power"
                                    let metric = row.metrics[key]
                                    LabeledContent(label, value: number(metric?.value, suffix: metric?.unit ?? ""))
                                    if let coverage = metric?.coverage, coverage < 0.99 {
                                        Text("\(label): \(Int(coverage * 100))% recorded coverage").font(.caption).foregroundStyle(.secondary)
                                    }
                                }
                                ForEach(row.warnings, id: \.self) { Text($0.replacingOccurrences(of: "_", with: " ")).font(.caption) }
                            } else { Text("Derived lap statistics unavailable on this server.").font(.caption) }
                        }
                    }
                    Text("Device totals stay unchanged. Derived values use the recorded portion of each lap; missing data is not extrapolated. GAP uses the independent Minetti estimate.")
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
            if let pace = bundle?.pace { ActivityPaceSection(pace: pace) }
            if let power = bundle?.power { ActivityPowerSection(power: power) }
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
        case .altitude: return "Elevation (\(UnitSystem.saved().elevationUnit))"
        case .pace: return "Pace (min/\(UnitSystem.saved().distanceUnit))"
        case .gap: return "Minetti GAP (min/\(UnitSystem.saved().distanceUnit))"
        case .heart: return "Heart rate (bpm)"
        case .cadence: return "Cadence (rpm)"
        case .power: return "Power (W)"
        }
    }
    func value(_ p: ActivityChartPoint) -> Double? {
        switch self {
        case .altitude: return p.altitudeM.map(UnitSystem.saved().elevation)
        case .pace: return p.paceSPerKm.map { UnitSystem.saved().paceSeconds($0) / 60 }
        case .gap: return p.gapPaceSPerKm.map { UnitSystem.saved().paceSeconds($0) / 60 }
        case .heart: return p.heartRateBpm
        case .cadence: return p.cadenceRpm
        case .power: return p.powerW
        }
    }
}

private struct LinkedActivityChart: View {
    let points: [ActivityChartPoint]
    let kind: ActivityChartKind
    /// In the displayed distance unit, like the chart axis.
    @Binding var selectedDistance: Double?
    private var selected: ActivityChartPoint? {
        guard let selectedDistance else { return nil }
        let units = UnitSystem.saved()
        return points.filter { $0.distanceM != nil }
            .min { abs(units.distance($0.distanceM!) - selectedDistance) < abs(units.distance($1.distanceM!) - selectedDistance) }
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
                        LineMark(x: .value("Distance (\(UnitSystem.saved().distanceUnit))", UnitSystem.saved().distance(x)), y: .value(kind.title, y), series: .value("Continuity", point.block))
                            .foregroundStyle(.teal)
                    }
                    if let selectedDistance, point.id == points.first?.id {
                        RuleMark(x: .value("Selected distance", selectedDistance)).foregroundStyle(.secondary)
                    }
                }
                .chartXScale(domain: 0...max(0.001, UnitSystem.saved().distance(points.last?.distanceM ?? 0)))
                .chartXSelection(value: $selectedDistance)
                .frame(height: 130).accessibilityIdentifier("activityChart_\(kind.rawValue)")
            } else { Text("No recorded data").font(.caption).foregroundStyle(.secondary) }
        }.padding(.vertical, 4)
    }
}

func pace(_ secondsPerKm: Double?, units: UnitSystem = .saved()) -> String { units.paceText(secondsPerKm) }
func elevation(_ meters: Double?) -> String { UnitSystem.saved().elevationText(meters) }
func speed(_ metersPerSecond: Double?) -> String { UnitSystem.saved().speedText(metersPerSecond) }


private struct ActivityContextSections: View {
    let context: ActivityContext
    let activityId: String

    var body: some View {
        if let route = context.route {
            Section("Matched route") {
                Text("\(route.name) · \(route.activityCount) activities")
                Text("Route matching is provisional and has only been validated on synthetic recordings.")
                    .font(.caption).foregroundStyle(.secondary)
                ForEach(route.activities) { activity in
                    NavigationLink { ActivityView(activity: activity) } label: {
                        VStack(alignment: .leading) {
                            Text(activity.name + (activity.id == activityId ? " (this activity)" : ""))
                            Text("\(activity.startDate?.formatted(date: .abbreviated, time: .omitted) ?? "Date unavailable") · \(distance(activity.analysis?.metrics["distance_m"]?.value)) · \(duration(activity.analysis?.metrics["moving_time_s"]?.value)) moving")
                                .font(.caption).foregroundStyle(.secondary)
                        }
                    }
                }
                if route.truncated { Text("Showing up to 10 activities on this route.").font(.caption) }
            }.accessibilityIdentifier("activityRoute")
        }
        let bestTop = context.bestEfforts.filter { ($0.rank ?? Int.max) <= 3 }
        let segmentTop = context.segmentEfforts.filter { ($0.rank ?? Int.max) <= 3 }
        if !bestTop.isEmpty || !segmentTop.isEmpty {
            Section("Top results") {
                ForEach(bestTop) { effort in
                    LabeledContent(effort.kind == "power" ? "\(duration(effort.target)) power" : UnitSystem.saved().targetText(effort.target), value: "#\(effort.rank!) · \(bestValue(effort))")
                }
                ForEach(segmentTop) { effort in
                    LabeledContent(effort.segmentName, value: "#\(effort.rank!) · \(duration(effort.elapsedS))")
                }
                Text("Ranks compare eligible, non-excluded efforts currently in this library.").font(.caption).foregroundStyle(.secondary)
            }
        }
        Section("Best efforts") {
            if context.bestEfforts.isEmpty { Text("No best efforts available.") }
            ForEach(context.bestEfforts) { effort in
                VStack(alignment: .leading, spacing: 4) {
                    LabeledContent(effort.kind == "power" ? "\(duration(effort.target)) power" : UnitSystem.saved().targetText(effort.target), value: bestValue(effort))
                    Text(status(effort.eligible, effort.excluded, effort.rank, effort.rankedCount)).font(.caption).foregroundStyle(.secondary)
                }
            }
            if context.bestEffortTotal > context.bestEfforts.count { Text("Showing \(context.bestEfforts.count) of \(context.bestEffortTotal) efforts.").font(.caption) }
        }.accessibilityIdentifier("activityBestEfforts")
        Section("Segments") {
            if context.segmentEfforts.isEmpty { Text("No segment efforts available.") }
            ForEach(context.segmentEfforts) { effort in
                VStack(alignment: .leading, spacing: 4) {
                    LabeledContent(effort.segmentName, value: duration(effort.elapsedS))
                    Text("\(distance(effort.distanceM)) · uncertainty ±\(number(effort.uncertaintyS, suffix: "s"))")
                        .font(.caption)
                    Text(status(effort.eligible, effort.excluded, effort.rank, effort.rankedCount)).font(.caption).foregroundStyle(.secondary)
                }
            }
            if context.segmentEffortTotal > context.segmentEfforts.count { Text("Showing \(context.segmentEfforts.count) of \(context.segmentEffortTotal) efforts.").font(.caption) }
            Text("Segment matching is provisional and has only been validated on synthetic recordings.").font(.caption).foregroundStyle(.secondary)
        }.accessibilityIdentifier("activitySegments")
    }
    private func bestValue(_ effort: ActivityContext.BestEffort) -> String {
        effort.kind == "power" ? number(effort.value, suffix: "W") : duration(effort.value)
    }
    private func status(_ eligible: Int, _ excluded: Int, _ rank: Int?, _ count: Int) -> String {
        let review = excluded != 0 ? "Excluded" : eligible == 0 ? "Not eligible · review data quality" : "Eligible"
        return rank.map { "\(review) · rank \($0) of \(count)" } ?? "\(review) · unranked"
    }
}
