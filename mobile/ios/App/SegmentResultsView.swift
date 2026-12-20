import SwiftUI
import MapKit
import Charts
import SkritaCore

struct SegmentResultsView: View {
    @EnvironmentObject private var model: LibraryModel
    let segmentID: String
    let suggested: Bool
    let initialEffortID: String?
    @State private var results: SegmentResults?
    @State private var selected: String?
    @State private var comparison: String?
    @State private var analysis: SegmentEffortAnalysis?
    @State private var overlay: SegmentEffortAnalysis?
    @State private var error: String?
    @State private var overlayError: String?
    @State private var fastest = false
    @State private var historyWindow = HistoryWindow(span: "all")
    @State private var chartWindow = 1.0
    @State private var chartPosition = 0.0
    @State private var analyzing = false
    @State private var cursor: Double?
    @State private var aerial = false
    @State private var dates: [String: Date] = [:]
    private let units = UnitSystem.saved()

    private var effort: SegmentResults.Effort? { results?.efforts.first { $0.id == selected } }
    private var best: [SegmentResults.Effort] { results?.efforts.filter { ($0.rank ?? 4) <= 3 } ?? [] }
    private var ordered: [SegmentResults.Effort] {
        let list = (results?.efforts ?? []).filter { item in
            guard let date = dates[item.id] else { return historyWindow.start == nil }
            return (historyWindow.start.map { date >= $0 } ?? true) && date < (Calendar.current.dateInterval(of: .day, for: historyWindow.end)?.end ?? historyWindow.end)
        }
        return fastest ? list : list.sorted { $0.start > $1.start }
    }
    private var point: SegmentEffortAnalysis.Point? {
        guard let cursor else { return nil }
        return analysis?.points.min { abs(units.distance($0.distanceM) - cursor) < abs(units.distance($1.distanceM) - cursor) }
    }
    private func choose(_ item: SegmentResults.Effort) {
        if selected != item.id {
            analysis = nil
            overlay = nil
            cursor = nil
            selected = item.id
            comparison = nil
        }
    }
    var body: some View {
        ScrollViewReader { proxy in
            List {
                if let results {
                    overview(results).id("overview")
                    if let effort {
                        summary(effort, results)
                        Section {
                            Picker("View", selection: $analyzing) {
                                Text("Your results").tag(false)
                                Text("Analyze effort").tag(true)
                            }.pickerStyle(.segmented).accessibilityIdentifier("segmentMode")
                        }
                        if analyzing {
                            if let analysis { analysisSection(analysis, results) }
                            else if let error { Text(error); Button("Retry analysis") { Task { await loadAnalysis() } } }
                            else { ProgressView("Loading effort analysis") }
                        } else {
                            history(results, proxy)
                        }
                    } else {
                        ContentUnavailableView("No matches yet", systemImage: "flag.checkered",
                            description: Text("Newly saved segments take time to compare with your history. Pull to refresh."))
                    }
                } else if let error { Text(error); Button("Try again") { Task { await load() } } }
                else { ProgressView("Loading your results") }
            }
            .listSectionSpacing(14)
            .navigationTitle(results?.name ?? "Your results")
            .navigationBarTitleDisplayMode(.inline)
            .task(id: model.connectionGeneration) { await load() }
            .task(id: selected) { await loadAnalysis() }
            .task(id: comparison) { await loadComparison() }
            .refreshable { await load() }
        }
    }

    private func overview(_ result: SegmentResults) -> some View {
        Section {
            let coords = result.points.map { CLLocationCoordinate2D(latitude: $0.latitude, longitude: $0.longitude) }
            if coords.count > 1 {
                RouteMap(points: coords, sections: [coords], cursor: point.map { .init(latitude: $0.latitude, longitude: $0.longitude) }, aerial: $aerial)
                    .frame(height: 184).listRowInsets(EdgeInsets())
            }
            HStack {
                stat("Distance", distance(result.distanceM))
                if let rise = analysis?.riseM { stat("Net elevation", (rise > 0 ? "+" : "") + elevation(rise)) }
                if let grade = analysis?.gradePercent { stat("Avg grade", String(format: "%.1f%%", grade)) }
            }
        } footer: {
            Text(suggested ? "Suggested segment · provisional times from the last scan" : "Personal segment · elapsed times include stops")
        }
    }

    private func summary(_ item: SegmentResults.Effort, _ result: SegmentResults) -> some View {
        Section {
            VStack(alignment: .leading, spacing: 10) {
                HStack {
                    Text(dates[item.id]?.formatted(date: .abbreviated, time: .shortened) ?? "Selected effort")
                    Spacer()
                    if item.id == initialEffortID { Text("This activity").fontWeight(.semibold) }
                }.font(.caption)
                HStack {
                    stat("Your time", duration(item.elapsedS))
                    let foot = SportDisplay(result.sport).usesPace
                    stat(foot ? "Avg pace" : "Avg speed", motion(item, foot))
                    if let rank = item.rank {
                        stat("Personal rank", "#\(rank) of \(result.efforts.filter { $0.rank != nil }.count)")
                    }
                }
                if item.excluded || !item.eligible {
                    Text(item.excluded ? "Excluded from personal results" : "Unranked · needs review")
                } else if let first = best.first {
                    Label(first.id == item.id ? (suggested ? "Fastest in this scan" : "Personal best")
                          : "\(duration(item.elapsedS - first.elapsedS)) behind your fastest · \(duration(first.elapsedS))",
                          systemImage: first.id == item.id ? "trophy.fill" : "stopwatch")
                    .font(.subheadline.bold()).foregroundStyle(Color.trailMint)
                }
            }.padding(.vertical, 6).foregroundStyle(.white)
                .listRowBackground(ContourBackground()).accessibilityIdentifier("segmentSelectedEffort")
            if let analysis, analysis.averageHeartRateBpm != nil || analysis.averagePowerW != nil || analysis.averageCadenceRpm != nil {
                HStack {
                    if let hr = analysis.averageHeartRateBpm { stat("Avg heart rate", number(hr, suffix: "bpm")) }
                    if let power = analysis.averagePowerW { stat("Avg power", number(power, suffix: "W")) }
                    if let cadence = analysis.averageCadenceRpm { stat("Avg cadence", number(cadence, suffix: "rpm")) }
                }
            }
            if let activity = model.activity(id: item.activityId) {
                NavigationLink { ActivityView(activity: activity) } label: {
                    Label(model.displayName(for: activity), systemImage: "arrow.up.forward.square").lineLimit(2)
                }.accessibilityIdentifier("segmentOpenActivity")
            }
        } footer: {
            Text("Timing uncertainty ±\(number(item.uncertaintyS, suffix: "s")). Small differences may reflect GPS sampling.")
        }
    }

    private func motion(_ item: SegmentResults.Effort, _ foot: Bool) -> String {
        guard item.distanceM > 0, item.elapsedS > 0 else { return "—" }
        return foot ? pace(1000 * item.elapsedS / item.distanceM)
                    : String(format: "%.1f %@", units.speed(item.distanceM / item.elapsedS), units.speedUnit)
    }

    private func history(_ result: SegmentResults, _ proxy: ScrollViewProxy) -> some View {
        Section {
            HistoryWindowControl(window: $historyWindow)
            let ranked = ordered.filter { $0.rank != nil }
            if !ranked.isEmpty {
                HistoryPlot(efforts: ranked, dates: dates, selected: selected, choose: choose)
                HStack {
                    Label("Selected", systemImage: "circle.fill").foregroundStyle(Color.trailAccent)
                    Label(suggested ? "Scan best" : "Personal best", systemImage: "circle.fill").foregroundStyle(.orange)
                }.font(.caption)
            }
            Picker("Sort", selection: $fastest) { Text("Recent").tag(false); Text("Fastest").tag(true) }.pickerStyle(.segmented)
            ForEach(ordered) { item in
                Button {
                    choose(item)
                    withAnimation { proxy.scrollTo("overview", anchor: .top) }
                } label: {
                    HStack {
                        VStack(alignment: .leading, spacing: 3) {
                            Text(dates[item.id]?.formatted(date: .abbreviated, time: .shortened) ?? "Date unavailable")
                                .font(.subheadline.weight(.semibold))
                            Text(model.displayName(id: item.activityId, fallback: item.activityName))
                                .font(.caption).foregroundStyle(.secondary).lineLimit(1)
                        }
                        Spacer()
                        if item.rank == 1 { Image(systemName: "trophy.fill").foregroundStyle(.orange) }
                        VStack(alignment: .trailing) {
                            Text(duration(item.elapsedS)).bold()
                            Text(item.rank == nil ? "Unranked" : motion(item, SportDisplay(result.sport).usesPace))
                                .font(.caption).foregroundStyle(.secondary)
                        }.monospacedDigit()
                        if item.id == selected { Image(systemName: "checkmark.circle.fill").foregroundStyle(Color.trailAccent) }
                    }.foregroundStyle(.primary)
                }.accessibilityIdentifier("segmentEffortRow")
            }
        } header: { Text("\(ordered.count) efforts") }
        footer: { Text("Only eligible efforts appear on the chart. Personal ranks cover the entire library.") }
    }

    private func analysisSection(_ profile: SegmentEffortAnalysis, _ result: SegmentResults) -> some View {
        Section {
            let choices = best.filter { $0.id != selected }
            if !choices.isEmpty {
                Picker("Compare with", selection: $comparison) {
                    Text("None").tag(String?.none)
                    ForEach(choices) { item in
                        Text("#\(item.rank ?? 0) · \(duration(item.elapsedS)) · \(dates[item.id]?.formatted(date: .abbreviated, time: .omitted) ?? "")").tag(Optional(item.id))
                    }
                }.accessibilityIdentifier("segmentCompare")
                if let overlayError { Text(overlayError).foregroundStyle(.secondary) }
                else if comparison != nil && overlay == nil { ProgressView("Loading comparison") }
                else if let overlay, let other = choices.first(where: { $0.id == overlay.id }), let effort {
                    let difference = effort.elapsedS - other.elapsedS
                    Text("Dashed lines show #\(other.rank ?? 0) at equal fractions of distance. \(difference == 0 ? "Times tied." : "You were \(duration(abs(difference))) \(difference > 0 ? "slower" : "faster").")")
                        .font(.caption).foregroundStyle(.secondary)
                }
            }
            if let point {
                Text("\(distance(point.distanceM)) · \(duration(point.elapsedS)) elapsed").font(.subheadline.bold()).monospacedDigit()
            } else { Text("Slide along a chart to inspect the same point on every plot.").font(.caption).foregroundStyle(.secondary) }
            let length = profile.points.last?.distanceM ?? result.distanceM
            distanceWindowControls(window: $chartWindow, position: $chartPosition)
                .onChange(of: chartWindow) { cursor = nil }
                .onChange(of: chartPosition) { cursor = nil }
            ForEach(EffortMetric.allCases, id: \.self) { metric in
                let chart = profile.plot(length: length, units: units) { metric.value($0, units) }
                if !chart.isEmpty {
                    let other = overlay?.plot(length: length, units: units) { metric.value($0, units) } ?? []
                    EffortPlot(metric: metric, units: units, length: length, data: chart,
                               reference: other, point: point, cursor: $cursor, window: chartWindow, position: chartPosition)
                }
            }
        }
    }
    private func load() async {
        let generation = model.connectionGeneration
        let prior = selected
        results = nil; analysis = nil; comparison = nil; overlay = nil; error = nil
        guard let client = model.segmentClient else { error = "Connect to your library to view results."; return }
        do {
            let value = try await client.segmentResults(segmentID, suggested: suggested)
            guard generation == model.connectionGeneration, !Task.isCancelled else { return }
            dates = Dictionary(uniqueKeysWithValues: value.efforts.compactMap { e in e.date.map { (e.id, $0) } })
            results = value
            let next = value.efforts.first(where: { $0.id == (prior ?? initialEffortID) }) ?? value.efforts.max { $0.start < $1.start }
            if next?.id == selected { await loadAnalysis() } else { selected = next?.id }
        } catch { if generation == model.connectionGeneration { self.error = model.describe(error) } }
    }
    private func loadAnalysis() async {
        analysis = nil; cursor = nil
        guard let selected, let client = model.segmentClient else { return }
        let generation = model.connectionGeneration
        do {
            let value = try await client.segmentAnalysis(segmentID, effort: selected, suggested: suggested)
            guard generation == model.connectionGeneration, self.selected == selected, !Task.isCancelled else { return }
            analysis = value; error = nil
        } catch { if generation == model.connectionGeneration, self.selected == selected { self.error = model.describe(error) } }
    }
    private func loadComparison() async {
        overlay = nil; overlayError = nil
        guard let comparison, let client = model.segmentClient else { return }
        let generation = model.connectionGeneration
        do {
            let value = try await client.segmentAnalysis(segmentID, effort: comparison, suggested: suggested)
            guard generation == model.connectionGeneration, self.comparison == comparison, !Task.isCancelled else { return }
            overlay = value
        } catch { if generation == model.connectionGeneration, self.comparison == comparison { overlayError = model.describe(error) } }
    }
}

private struct HistoryPlot: View {
    let efforts: [SegmentResults.Effort]
    let dates: [String: Date]
    let selected: String?
    let choose: (SegmentResults.Effort) -> Void
    @State private var cursor: Date?
    var body: some View {
        let times = efforts.map(\.elapsedS)
        let low = times.min() ?? 0, high = times.max() ?? 0
        let padding = max(5, (high - low) * 0.1)
        Chart {
            if let item = efforts.first(where: { $0.id == selected }) {
                RuleMark(y: .value("Selected time", item.elapsedS)).foregroundStyle(Color.trailAccent.opacity(0.5))
            }
            ForEach(efforts) { item in
                if let date = dates[item.id] {
                    PointMark(x: .value("Date", date), y: .value("Elapsed seconds", item.elapsedS))
                        .symbolSize(item.id == selected || item.rank == 1 ? 76 : 22)
                        .foregroundStyle(item.rank == 1 ? Color.orange : item.id == selected ? Color.trailAccent : Color.secondary.opacity(0.55))
                }
            }
        }
        .chartYScale(domain: max(0, low - padding)...(high + padding))
        .chartYAxis {
            AxisMarks(values: .automatic(desiredCount: 4)) { value in
                AxisGridLine()
                if let seconds = value.as(Double.self) { AxisValueLabel { Text(duration(seconds)) } }
            }
        }
        .chartXSelection(value: $cursor)
        .onChange(of: cursor) { _, date in
            guard let date else { return }
            func difference(_ e: SegmentResults.Effort) -> Double { abs(dates[e.id]?.timeIntervalSince(date) ?? .infinity) }
            if let nearest = efforts.min(by: { difference($0) < difference($1) }) { choose(nearest) }
        }
        .frame(height: 148).accessibilityIdentifier("segmentHistoryChart")
    }
}

private enum EffortMetric: CaseIterable {
    case altitude, speed, heart, power, cadence
    func title(_ units: UnitSystem) -> String {
        switch self {
        case .altitude: return "Elevation · \(units.elevationUnit)"
        case .speed: return "Speed · \(units.speedUnit)"
        case .heart: return "Heart rate · bpm"
        case .power: return "Power · W"
        case .cadence: return "Cadence · rpm"
        }
    }
    func value(_ p: SegmentEffortAnalysis.Point, _ units: UnitSystem) -> Double? {
        switch self {
        case .altitude: return p.altitudeM.map(units.elevation)
        case .speed: return p.speedMps.map(units.speed)
        case .heart: return p.heartRateBpm
        case .power: return p.powerW
        case .cadence: return p.cadenceRpm
        }
    }
    var color: Color {
        switch self {
        case .altitude: return .trailAccent
        case .speed: return .blue
        case .heart: return .pink
        case .power: return .purple
        case .cadence: return .orange
        }
    }
}

private struct EffortPlot: View {
    let metric: EffortMetric
    let units: UnitSystem
    let length: Double
    let data, reference: [SegmentEffortAnalysis.ChartSample]
    let point: SegmentEffortAnalysis.Point?
    @Binding var cursor: Double?
    let window: Double
    let position: Double

    var body: some View {
        let title = metric.title(units)
        let total = max(0.001, units.distance(length))
        let start = total * (1 - window) * position
        let domain = start...(start + total * window)
        let visible = data.filter { domain.contains($0.distance) }
        let comparison = reference.filter { domain.contains($0.distance) }
        let values = (visible + comparison).map(\.value)
        let low = values.min() ?? 0, high = values.max() ?? 1
        let padding = max(1, (high - low) * 0.08)
        VStack(alignment: .leading, spacing: 8) {
            HStack {
                Text(title).font(.subheadline.bold())
                Spacer()
                if let point {
                    Text(metric.value(point, units).map { String(format: "%.1f", $0) } ?? "—")
                        .monospacedDigit().foregroundStyle(metric.color)
                }
            }
            Chart {
                ForEach(comparison) { sample in
                    LineMark(x: .value("Distance", sample.distance), y: .value(title, sample.value),
                             series: .value("Run", "other\(sample.block)"))
                        .foregroundStyle(Color.secondary).lineStyle(.init(lineWidth: 1.4, dash: [4, 3]))
                }
                ForEach(visible) { sample in
                    LineMark(x: .value("Distance", sample.distance), y: .value(title, sample.value),
                             series: .value("Run", "selected\(sample.block)"))
                        .foregroundStyle(metric.color).lineStyle(.init(lineWidth: 1.8))
                }
                if let cursor { RuleMark(x: .value("Position", cursor)).foregroundStyle(.secondary) }
            }
            .chartXAxisLabel(units.distanceUnit)
            .chartXScale(domain: domain)
            .chartYScale(domain: (low - padding)...(high + padding))
            .chartXSelection(value: $cursor)
            .frame(height: 125)
        }.padding(.vertical, 5)
    }
}
