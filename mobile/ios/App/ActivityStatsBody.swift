import SwiftUI
import Charts
import SkritaCore

/// Presentation only: all calculation and missing-data decisions belong to the server.
struct ActivityStatsBody: View {
    let activity: ActivitySummary
    let bundle: ActivityBundle?
    @Binding var selectedDistance: Double?
    @State private var splitUnit = UnitSystem.saved().splitKey
    @State private var chosenCharts: Set<String>?
    @State private var chartWindow = 1.0
    @State private var chartPosition = 0.0
    private var analysis: Analysis? { bundle?.detail.analysis ?? activity.analysis }
    private var profile: SportDisplay { SportDisplay(bundle?.detail.displaySport ?? activity.presentationSport) }
    private var foot: Bool { profile.usesPace }
    private var visibleCharts: Set<String> { chosenCharts ?? profile.defaultCharts }

    var body: some View {
        if let analysis {
            Section("Metrics") {
                LazyVGrid(columns: [GridItem(.flexible(), alignment: .leading), GridItem(.flexible(), alignment: .leading)], spacing: 18) {
                    headline("Distance", distance(analysis.metrics["distance_m"]?.value))
                    headline("Moving time", duration(analysis.metrics["moving_time_s"]?.value))
                    if profile.downhill {
                        headline("Descent", elevation(analysis.metrics["elevation_loss_m"]?.value))
                    } else if let gain = analysis.metrics["elevation_gain_m"]?.value {
                        headline("Elevation gain", elevation(gain))
                    }
                    if foot {
                        headline("Moving pace", pace(analysis.metrics["average_moving_pace_s_per_km"]?.value))
                        if let gap = analysis.metrics["average_gap_pace_s_per_km"]?.value {
                            headline("Minetti GAP", pace(gap))
                        }
                    } else if let velocity = analysis.metrics["average_moving_speed_mps"]?.value {
                        headline("Moving speed", speed(velocity))
                    }
                    if let watts = analysis.metrics["average_power_w"]?.value {
                        headline("Average power", number(watts, suffix: "W"))
                    }
                    if let heart = analysis.metrics["average_heart_rate_bpm"]?.value {
                        headline("Average heart rate", number(heart, suffix: "bpm"))
                    }
                    if let calories = bundle?.detail.sourceSummary?.caloriesKcal {
                        headline("Calories", number(calories, suffix: "kcal"))
                    }
                }.padding(.vertical, 8).accessibilityIdentifier("activityHeadline")
                LabeledContent("Elapsed time", value: duration(analysis.metrics["elapsed_s"]?.value))
                LabeledContent("Timer time", value: duration(analysis.metrics["timer_s"]?.value))
                if let steps = bundle?.detail.garmin?.values["cadence_spm"] {
                    LabeledContent("Garmin run cadence", value: number(steps, suffix: "spm"))
                } else if let cadence = analysis.metrics["average_cadence_rpm"]?.value {
                    LabeledContent("Recorded cadence", value: number(cadence, suffix: "rpm"))
                }
                if let ascent = analysis.metrics["device_ascent_m"]?.value {
                    LabeledContent("Device elevation gain", value: elevation(ascent))
                }
                if profile.downhill {
                    LabeledContent("Elevation gain", value: elevation(analysis.metrics["elevation_gain_m"]?.value))
                    Text("Speed and descent cover the recorded activity, which can include lifts and traverses.")
                        .font(.caption).foregroundStyle(.secondary)
                } else if let loss = analysis.metrics["elevation_loss_m"]?.value {
                    LabeledContent("Elevation loss", value: elevation(loss))
                }
                ForEach(["moving_time_s", "elevation_gain_m", "average_gap_pace_s_per_km"], id: \.self) { key in
                    if (key != "average_gap_pace_s_per_km" || foot), let coverage = analysis.metrics[key]?.coverage, coverage < 0.99 {
                        Text("\(key == "moving_time_s" ? "Moving time" : key == "elevation_gain_m" ? "Elevation" : "GAP"): \(Int(coverage * 100))% data coverage")
                            .font(.caption).foregroundStyle(.secondary)
                    }
                }
                if foot, analysis.metrics["average_gap_pace_s_per_km"]?.value != nil { Text("GAP uses the Minetti running-cost model. Terrain and technical difficulty are not modeled.").font(.caption).foregroundStyle(.secondary) }
            }
            if let context = bundle?.context {
                ActivitySegmentHits(context: context)
            }
            if let terrain = bundle?.detail.terrain, !terrain.legs.isEmpty {
                TerrainCard(terrain: terrain)
            }
            if let source = bundle?.detail.garmin {
                GarminActivityCard(source: source)
            }
            if let charts = bundle?.charts, !charts.points.isEmpty {
                chartSection(charts)
            }
            if let context = bundle?.context { ActivityContextSections(context: context, activityId: activity.id) }
            if let splits = analysis.splits {
                Section("Splits") {
                    Picker("Split distance", selection: $splitUnit) {
                        Text("Miles").tag("mile"); Text("Kilometers").tag("km")
                    }.pickerStyle(.segmented).accessibilityIdentifier("splitUnits")
                    Text(foot ? "Split · pace · GAP · elevation · heart rate" : "Split · moving speed · elevation · heart rate").font(.caption).foregroundStyle(.secondary)
                    ForEach(splits[splitUnit] ?? []) { split in
                        VStack(alignment: .leading, spacing: 4) {
                            HStack {
                                Text("\(split.ordinal)\(split.partial ? "*" : "")").frame(width: 28, alignment: .leading)
                                if foot {
                                    Text(pace(split.movingPaceSPerKm, units: splitUnit == "mile" ? .imperial : .metric))
                                    Spacer()
                                    Text(pace(split.gapPaceSPerKm, units: splitUnit == "mile" ? .imperial : .metric))
                                } else {
                                    Text(UnitSystem.saved().speedFromPace(split.movingPaceSPerKm))
                                    Spacer()
                                }
                                Text(elevation(split.elevationChangeM))
                                Text(number(split.averageHeartRateBpm, suffix: "bpm"))
                            }.font(.caption).monospacedDigit()
                            if split.partial { Text("Partial · \(distance(split.distanceM))").font(.caption2).foregroundStyle(.secondary) }
                            if foot, let coverage = split.gapCoverage, coverage < 0.99 {
                                Text("GAP: \(Int(coverage * 100))% coverage").font(.caption2).foregroundStyle(.secondary)
                            }
                        }
                    }
                    Text("Splits restart after recording gaps or timer pauses. * marks a partial split.").font(.caption).foregroundStyle(.secondary)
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
                                let movingPace = row.metrics["average_moving_pace_s_per_km"]?.value
                                if foot {
                                    LabeledContent("Moving pace", value: pace(movingPace))
                                    LabeledContent("Minetti GAP", value: pace(row.metrics["average_gap_pace_s_per_km"]?.value))
                                } else {
                                    LabeledContent("Moving speed", value: UnitSystem.saved().speedFromPace(movingPace))
                                }
                                ForEach(["average_heart_rate_bpm", "average_cadence_rpm", "average_power_w"].filter { row.metrics[$0]?.value != nil }, id: \.self) { key in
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
                    Text("Device totals stay unchanged. Derived values use the recorded portion of each lap; missing data is not extrapolated.")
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

    private func chartSection(_ charts: ActivityCharts) -> some View {
        let available = ActivityChartKind.allCases.filter { kind in
            charts.points.contains { $0.distanceM != nil && kind.value($0) != nil }
        }
        return Section("Charts") {
            if available.isEmpty {
                Text("No distance-based chart data.").font(.caption)
            } else {
                Menu("Visible charts") {
                    ForEach(available) { kind in
                        Toggle(kind.title, isOn: Binding(get: { visibleCharts.contains(kind.rawValue) }, set: { enabled in
                            var next = visibleCharts
                            if enabled { next.insert(kind.rawValue) } else { next.remove(kind.rawValue) }
                            chosenCharts = next
                        }))
                    }
                }
                distanceWindowControls(window: $chartWindow, position: $chartPosition)
                    .onChange(of: chartWindow) { selectedDistance = nil }
                    .onChange(of: chartPosition) { selectedDistance = nil }
                ForEach(available.filter { visibleCharts.contains($0.rawValue) }) { kind in
                    LinkedActivityChart(points: charts.points, kind: kind, selectedDistance: $selectedDistance, window: chartWindow, position: chartPosition)
                }
                Text("Slide across a chart to compare values at the same distance. The plots show up to 2,000 samples.")
                    .font(.caption).foregroundStyle(.secondary)
                if visibleCharts.contains("speed"), available.contains(.speed) {
                    Text("Speed uses device readings where available and valid distance intervals elsewhere.")
                        .font(.caption).foregroundStyle(.secondary)
                }
            }
        }
    }

    private func headline(_ label: String, _ value: String) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(label).font(.caption).foregroundStyle(.secondary)
            Text(value).font(.system(.title2, design: .rounded, weight: .bold)).monospacedDigit()
                .foregroundStyle(Color.trailAccent).minimumScaleFactor(0.7).lineLimit(1)
        }
    }
}

private enum ActivityChartKind: String, CaseIterable, Identifiable {
    case altitude, speed, pace, gap, heart, cadence, power
    var id: String { rawValue }
    var title: String {
        switch self {
        case .speed: return "Speed (\(UnitSystem.saved().speedUnit))"
        case .altitude: return "Elevation (\(UnitSystem.saved().elevationUnit))"
        case .pace: return "Pace (min/\(UnitSystem.saved().distanceUnit))"
        case .gap: return "Minetti GAP (min/\(UnitSystem.saved().distanceUnit))"
        case .heart: return "Heart rate (bpm)"
        case .cadence: return "Cadence (rpm)"
        case .power: return "Power (W)"
        }
    }
    var color: Color {
        switch self {
        case .altitude: return .trailAccent
        case .speed: return .blue
        case .pace, .gap: return .teal
        case .heart: return .pink
        case .cadence: return .purple
        case .power: return .orange
        }
    }
    func value(_ p: ActivityChartPoint) -> Double? {
        switch self {
        case .speed: return p.speedMps.map(UnitSystem.saved().speed)
        case .altitude: return p.altitudeM.map(UnitSystem.saved().elevation)
        case .pace: return p.paceSPerKm.map { UnitSystem.saved().paceSeconds($0) / 60 }
        case .gap: return p.gapPaceSPerKm.map { UnitSystem.saved().paceSeconds($0) / 60 }
        case .heart: return p.heartRateBpm
        case .cadence: return p.cadenceRpm
        case .power: return p.powerW
        }
    }
}

private struct ElevationScale: ViewModifier {
    let domain: ClosedRange<Double>?
    func body(content: Content) -> some View {
        if let domain { content.chartYScale(domain: domain) }
        else { content }
    }
}

private struct LinkedActivityChart: View {
    let points: [ActivityChartPoint]
    let kind: ActivityChartKind
    /// In the displayed distance unit, like the chart axis.
    @Binding var selectedDistance: Double?
    let window: Double
    let position: Double
    private var domain: ClosedRange<Double> {
        let total = max(0.001, UnitSystem.saved().distance(points.last?.distanceM ?? 0))
        let width = total * window
        let start = (total - width) * position
        return start...(start + width)
    }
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
                if let selected {
                    let readout = kind.value(selected).map { String(format: kind == .speed ? "%.1f" : "%.0f", $0) } ?? "—"
                    Text(readout).font(.subheadline.bold()).monospacedDigit().foregroundStyle(kind.color)
                }
            }
            if points.contains(where: { $0.distanceM != nil && kind.value($0) != nil }) {
                let units = UnitSystem.saved()
                let range = domain
                let visible = points.filter { point in point.distanceM.map { range.contains(units.distance($0)) } ?? false }
                Chart(visible) { point in
                    if let x = point.distanceM, let y = kind.value(point) {
                        LineMark(x: .value("Distance (\(units.distanceUnit))", units.distance(x)), y: .value(kind.title, y), series: .value("Continuity", point.block))
                            .foregroundStyle(kind.color).lineStyle(StrokeStyle(lineWidth: 1.8, lineJoin: .round))
                    }
                    if let selectedDistance, point.id == visible.first?.id {
                        RuleMark(x: .value("Selected distance", selectedDistance)).foregroundStyle(.secondary)
                    }
                }
                .chartXScale(domain: domain)
                .modifier(ElevationScale(domain: kind == .altitude
                    ? UnitSystem.saved().elevationDomain(visible.compactMap { $0.distanceM == nil ? nil : $0.altitudeM })
                    : nil))
                .chartXSelection(value: $selectedDistance)
                .frame(height: 130).accessibilityIdentifier("activityChart_\(kind.rawValue)")
            } else { Text("No recorded data").font(.caption).foregroundStyle(.secondary) }
        }.padding(.vertical, 4)
    }
}

func distanceWindowControls(window: Binding<Double>, position: Binding<Double>) -> some View {
    VStack(alignment: .leading) {
        Picker("Distance window", selection: window) {
            Text("All").tag(1.0)
            Text("Half").tag(0.5)
            Text("Quarter").tag(0.25)
        }.pickerStyle(.segmented)
        if window.wrappedValue < 1 {
            HStack { Text("Start"); Slider(value: position); Text("End") }.font(.caption)
        }
    }
}

func pace(_ secondsPerKm: Double?, units: UnitSystem = .saved()) -> String { units.paceText(secondsPerKm) }
func elevation(_ meters: Double?) -> String { UnitSystem.saved().elevationText(meters) }
func speed(_ metersPerSecond: Double?) -> String { UnitSystem.saved().speedText(metersPerSecond) }


private struct ActivityContextSections: View {
    @EnvironmentObject private var model: LibraryModel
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
                            Text(model.displayName(for: activity) + (activity.id == activityId ? " (this activity)" : ""))
                            Text("\(activity.startDate?.formatted(date: .abbreviated, time: .omitted) ?? "Date unavailable") · \(distance(activity.analysis?.metrics["distance_m"]?.value)) · \(duration(activity.analysis?.metrics["moving_time_s"]?.value)) moving")
                                .font(.caption).foregroundStyle(.secondary)
                        }
                    }
                }
                if route.truncated { Text("Showing up to 10 activities on this route.").font(.caption) }
            }.accessibilityIdentifier("activityRoute")
        }
        let bestTop = context.bestEfforts.filter { ($0.rank ?? Int.max) <= 3 }
        if !bestTop.isEmpty {
            Section("Top results") {
                ForEach(bestTop) { effort in
                    LabeledContent(effort.kind == "power" ? "\(duration(effort.target)) power" : UnitSystem.saved().targetText(effort.target), value: "#\(effort.rank!) · \(bestValue(effort))")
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
    }
    private func bestValue(_ effort: ActivityContext.BestEffort) -> String {
        effort.kind == "power" ? number(effort.value, suffix: "W") : duration(effort.value)
    }
    private func status(_ eligible: Int, _ excluded: Int, _ rank: Int?, _ count: Int) -> String {
        let review = excluded != 0 ? "Excluded" : eligible == 0 ? "Not eligible · review data quality" : "Eligible"
        return rank.map { "\(review) · rank \($0) of \(count)" } ?? "\(review) · unranked"
    }
}

private struct ActivitySegmentHits: View {
    @EnvironmentObject private var model: LibraryModel
    let context: ActivityContext

    var body: some View {
        let suggestions = context.suggestedSegments ?? []
        Section {
            if context.segmentEfforts.isEmpty && suggestions.isEmpty {
                Text("No segments matched this activity.").foregroundStyle(.secondary)
            }
            ForEach(context.segmentEfforts) { item in
                if model.supportsSegmentResults {
                    NavigationLink {
                        SegmentResultsView(segmentID: item.segmentId, suggested: false, initialEffortID: item.id)
                    } label: { savedLabel(item) }
                    .accessibilityIdentifier("savedSegmentHit")
                } else { savedLabel(item) }
            }
            ForEach(suggestions) { item in
                NavigationLink {
                    SegmentResultsView(segmentID: item.segmentId, suggested: true, initialEffortID: item.id)
                } label: {
                    let rise = item.riseM.map { " · " + ($0 > 0 ? "+" : "") + elevation($0) } ?? ""
                    hit(item.segmentName, item.elapsedS, distance(item.distanceM) + rise,
                        "Suggested · #\(item.rank) of \(item.rankedCount)", "sparkles")
                }.accessibilityIdentifier("suggestedSegmentHit")
            }
            if context.suggestionsStale == true && model.supportsDiscovery {
                NavigationLink { DiscoveryView() } label: {
                    Label("Update suggestions in Explore", systemImage: "arrow.clockwise")
                }
            }
        } header: {
            Text("Segments")
        } footer: {
            if !suggestions.isEmpty { Text("Suggested times are provisional. Save a segment to check your full history.") }
            if context.segmentEffortTotal > context.segmentEfforts.count || (context.suggestedSegmentTotal ?? 0) > suggestions.count {
                Text("Showing the first matches in each group.")
            }
        }
    }

    private func savedLabel(_ item: ActivityContext.SegmentEffort) -> some View {
        let status = item.excluded != 0 ? "Excluded" : item.rank.map { "Personal #\($0) of \(item.rankedCount)" } ?? "Needs review"
        return hit(item.segmentName, item.elapsedS, distance(item.distanceM), status, "flag.checkered")
    }
    private func hit(_ name: String, _ time: Double, _ detail: String, _ status: String, _ icon: String) -> some View {
        HStack(spacing: 10) {
            Image(systemName: icon).foregroundStyle(Color.trailAccent).accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 4) {
                Text(name).font(.headline)
                Text(detail).font(.subheadline).foregroundStyle(.secondary)
                Text(status).font(.caption.weight(.semibold)).foregroundStyle(Color.trailAccent)
            }
            Spacer()
            Text(duration(time)).font(.system(.headline, design: .rounded)).monospacedDigit()
        }.padding(.vertical, 4)
    }
}
