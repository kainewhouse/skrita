import SwiftUI
import SkritaCore

/// How hard to train today, what to focus on, and what is changing.
/// The server calculates and writes the guidance; these views only present it.
struct InsightsView: View {
    @EnvironmentObject private var model: LibraryModel
    @AppStorage(UnitSystem.defaultsKey) private var units = UnitSystem.imperial
    @State private var insights: Insights?
    @State private var loaded: String?
    @State private var error: String?

    private var day: String { ActivitySearchQuery.day(HistoryWindow.today, in: .current) }
    private var key: String { "\(model.connectionGeneration)|\(day)" }

    var body: some View {
        List {
            if let insights, loaded == key {
                if let error {
                    Section {
                        Text(error).font(.caption).foregroundStyle(.orange)
                        Button("Retry") { Task { await load() } }
                    }
                }
                today(insights.today)
                if model.supportsCoach { CoachSection(day: day) }
                if model.supportsSessionLog { SessionLogSection(day: day) { Task { await load() } } }
                focus(insights.focus)
                week(insights.week)
                block(insights.block)
                intensity(insights.intensity)
                recovery(insights.patterns)
                about(insights)
            } else if let error {
                Section { Text(error); Button("Retry") { Task { await load() } } }
            } else {
                ProgressView("Loading insights")
            }
        }
        .listSectionSpacing(14)
        .navigationTitle("Insights")
        .refreshable { await load() }
        .task(id: key) { await load() }
    }

    private func load() async {
        let requested = key
        if loaded != requested { insights = nil }
        error = nil
        guard model.supportsInsights else { error = "Connect to a library that offers insights."; return }
        do {
            let result = try await model.insights(asOf: day)
            guard !Task.isCancelled, requested == key else { return }
            insights = result
            loaded = requested
        } catch {
            if Task.isCancelled || requested != key { return }
            if case APIError.cancelled = error { return }
            self.error = model.describe(error)
        }
    }

    // MARK: Today

    private func today(_ today: Insights.Today) -> some View {
        Section("Today") {
            VStack(alignment: .leading, spacing: 8) {
                HStack(alignment: .firstTextBaseline, spacing: 10) {
                    Image(systemName: InsightState.symbol(today.state)).font(.title2)
                        .foregroundStyle(InsightState.color(today.state)).accessibilityHidden(true)
                    Text(today.title).font(.title2.bold()).fixedSize(horizontal: false, vertical: true)
                }
                .accessibilityElement(children: .combine)
                .accessibilityIdentifier("insightsState")
                ForEach(Array(today.reasons.enumerated()), id: \.offset) { _, reason in
                    Text(reason).font(.subheadline).foregroundStyle(.secondary)
                }
            }.padding(.vertical, 4)
            RangeBar(title: "Overnight HRV", unit: "ms", spoken: "milliseconds", digits: 0, reading: today.hrv)
            RangeBar(title: "Resting heart rate", unit: "bpm", spoken: "beats per minute", digits: 1, reading: today.restingHr)
        }
    }

    // MARK: Focus

    @ViewBuilder private func focus(_ items: [Insights.Focus]) -> some View {
        if !items.isEmpty {
            Section("Focus on") {
                ForEach(items) { item in
                    VStack(alignment: .leading, spacing: 5) {
                        Text(item.title).font(.headline)
                        Text(item.detail).font(.subheadline).foregroundStyle(.secondary)
                        if let address = item.sourceUrl, let url = URL(string: address) {
                            Link(item.source ?? "Source", destination: url).font(.caption)
                                .multilineTextAlignment(.leading)
                                .buttonStyle(.borderless)
                        }
                    }.padding(.vertical, 3)
                }
            }
        }
    }

    // MARK: This week

    private func week(_ week: Insights.Week) -> some View {
        Section("This week") {
            VStack(alignment: .leading, spacing: 8) {
                Text("Load so far: \(whole(week.soFar))").font(.headline)
                if let low = week.low, let high = week.high {
                    LoadBar(value: week.soFar, low: low, high: high)
                    Text("Suggested range \(whole(low))–\(whole(high))").font(.caption).foregroundStyle(.secondary)
                }
                Text(week.text).font(.subheadline)
            }.padding(.vertical, 4)
            if let longest = week.longestRunM, let cap = week.runCapM {
                Text("Longest run in 30 days \(units.distanceText(longest, digits: 1)); keep the next one under \(units.distanceText(cap, digits: 1)).")
                    .font(.subheadline)
                    .accessibilityIdentifier("insightsRunCap")
            }
            Text("These are starting points, not limits.").font(.caption).foregroundStyle(.secondary)
        }
    }

    private func whole(_ value: Double) -> String { value.formatted(.number.precision(.fractionLength(0))) }

    // MARK: Last 4 weeks

    private func block(_ block: Insights.Block) -> some View {
        Section {
            ForEach(block.measures) { measure in
                VStack(alignment: .leading, spacing: 4) {
                    ViewThatFits(in: .horizontal) {
                        HStack { Text(measure.title).font(.subheadline); Spacer(); TrendMark(trend: measure.trend) }
                        VStack(alignment: .leading, spacing: 3) {
                            Text(measure.title).font(.subheadline)
                            TrendMark(trend: measure.trend)
                        }
                    }
                    Text(value(measure, measure.current)).font(.system(.title3, design: .rounded, weight: .bold))
                    Text("Usual \(value(measure, measure.usual)) · Last year \(value(measure, measure.lastYear))")
                        .font(.caption).foregroundStyle(.secondary)
                }
                .padding(.vertical, 2)
                .accessibilityElement(children: .combine)
                .accessibilityIdentifier("insightsMeasure_\(measure.id)")
            }
        } header: {
            Text("Last 4 weeks")
        } footer: {
            Text("Usual is the previous \(block.usualWeeks) weeks. Last year is the same weeks a year ago.")
        }
    }

    private func value(_ measure: Insights.Measure, _ number: Double?) -> String {
        guard let number, number.isFinite else { return "–" }
        func digits(_ count: Int) -> String { number.formatted(.number.precision(.fractionLength(count))) }
        switch measure.id {
        case "climb_m": return units.elevationText(number)
        case "sleep_h":
            let minutes = Int((number * 60).rounded())
            return "\(minutes / 60)h \(minutes % 60)m"
        case "hours", "vo2max": return suffixed(digits(1), measure.unit)
        default: return suffixed(digits(0), measure.unit)
        }
    }

    private func suffixed(_ text: String, _ unit: String) -> String { unit.isEmpty ? text : text + " " + unit }

    // MARK: Intensity

    private func intensity(_ intensity: Insights.Intensity) -> some View {
        let parts: [(String, Double?, Color)] = [
            ("Easy", intensity.easy, .teal), ("Moderate", intensity.moderate, .yellow), ("Hard", intensity.hard, .red)
        ]
        let known = parts.compactMap { part in part.1.map { (part.0, $0, part.2) } }
        return Section("Intensity") {
            if known.isEmpty {
                Text("No heart-rate time in the last \(intensity.days) days.").font(.subheadline).foregroundStyle(.secondary)
            } else {
                VStack(alignment: .leading, spacing: 8) {
                    GeometryReader { area in
                        HStack(spacing: 2) {
                            ForEach(known, id: \.0) { part in
                                Rectangle().fill(part.2).frame(width: max(0, (area.size.width - 4) * part.1))
                            }
                        }
                    }
                    .frame(height: 16).clipShape(Capsule()).accessibilityHidden(true)
                    ForEach(known, id: \.0) { part in
                        HStack(spacing: 8) {
                            Circle().fill(part.2).frame(width: 10, height: 10).accessibilityHidden(true)
                            Text("\(part.0) \(part.1.formatted(.percent.precision(.fractionLength(0))))").font(.subheadline)
                        }
                    }
                    Text("Share of heart-rate time over the last \(intensity.days) days.")
                        .font(.caption).foregroundStyle(.secondary)
                }.padding(.vertical, 4)
            }
        }
    }

    // MARK: Recovery patterns

    private func recovery(_ patterns: Insights.Patterns) -> some View {
        let order = ["clear": 0, "no_clear_pattern": 1]
        let items = patterns.items.enumerated().sorted {
            (order[$0.element.state] ?? 2, $0.offset) < (order[$1.element.state] ?? 2, $1.offset)
        }.map(\.element)
        return Section("What affects your recovery") {
            if items.isEmpty {
                Text("Not enough nights yet").font(.subheadline).foregroundStyle(.secondary)
            }
            ForEach(items) { item in
                VStack(alignment: .leading, spacing: 4) {
                    if item.state == "clear", let difference = item.difference {
                        Text(signed(difference, unit: item.unit))
                            .font(.system(.title3, design: .rounded, weight: .bold))
                        Text(item.title).font(.subheadline)
                    } else {
                        Text(item.title).font(.subheadline).foregroundStyle(.secondary)
                        Text(item.state == "not_enough_nights" ? "Not enough nights yet" : "No clear link in your data")
                            .font(.caption).foregroundStyle(.secondary)
                    }
                }
                .padding(.vertical, 2)
                .accessibilityElement(children: .combine)
                .accessibilityIdentifier("insightsPattern_\(item.id)")
            }
            if patterns.rebound.contains(where: { $0.changePct != nil }) {
                VStack(alignment: .leading, spacing: 6) {
                    Text("HRV after a big day, with light days after it").font(.subheadline.weight(.semibold))
                    ForEach(patterns.rebound) { row in
                        LabeledContent(row.daysAfter == 1 ? "1 day after" : "\(row.daysAfter) days after",
                                       value: row.changePct.map { signed($0, unit: "%") } ?? "–")
                            .font(.subheadline)
                    }
                    Text("Compared with your usual. “–” means not enough nights yet.")
                        .font(.caption).foregroundStyle(.secondary)
                }
                .padding(.vertical, 3)
            }
        }
    }

    private func signed(_ value: Double, unit: String) -> String {
        let digits = abs(value) < 10 && unit != "%" ? 1 : 0
        let magnitude = abs(value).formatted(.number.precision(.fractionLength(digits)))
        let sign = value < 0 && magnitude != "0" ? "−" : value > 0 && magnitude != "0" ? "+" : ""
        return sign + magnitude + (unit == "%" ? "%" : " " + unit)
    }

    // MARK: About

    private func about(_ insights: Insights) -> some View {
        Section("About") {
            Text("These are patterns in your data, not proven causes, and not medical advice.")
                .font(.caption).foregroundStyle(.secondary)
                .accessibilityIdentifier("insightsAbout")
            if insights.unscoredActivities > 0 {
                Text(insights.unscoredActivities == 1
                     ? "1 activity in the last four weeks has no load."
                     : "\(insights.unscoredActivities) activities in the last four weeks have no load.")
                    .font(.caption).foregroundStyle(.secondary)
            }
            ForEach(insights.sources, id: \.url) { source in
                if let url = URL(string: source.url) {
                    Link(source.label, destination: url).font(.caption)
                }
            }
        }
    }
}

/// The Home entry. It loads on its own so that the other Home cards never wait for it.
struct InsightsCard: View {
    @EnvironmentObject private var model: LibraryModel
    @State private var insights: Insights?
    @State private var loaded: String?
    @State private var generation: UUID?

    private var shown: Insights? { generation == model.connectionGeneration ? insights : nil }
    private var day: String { ActivitySearchQuery.day(HistoryWindow.today, in: .current) }
    private var key: String {
        "\(model.connectionGeneration)|\(day)|\(model.snapshot?.savedAt.timeIntervalSince1970 ?? 0)"
    }

    var body: some View {
        Section {
            NavigationLink { InsightsView() } label: {
                // One label for every state: swapping views when loading ends can swallow a tap.
                HStack(alignment: .top, spacing: 12) {
                    Image(systemName: shown.map { InsightState.symbol($0.today.state) } ?? "lightbulb").font(.title2)
                        .foregroundStyle(shown.map { InsightState.color($0.today.state) } ?? .trailAccent)
                        .accessibilityHidden(true)
                    VStack(alignment: .leading, spacing: 4) {
                        Text(shown?.today.title ?? "Insights").font(.headline)
                        Text(shown?.focus.first.map { "Focus: \($0.title)" } ?? "Today, this week and your recovery")
                            .font(.subheadline).foregroundStyle(.secondary)
                    }
                }.padding(.vertical, 3)
            }
            .accessibilityIdentifier("homeInsights")
            .task(id: key) { await load() }
        }.listSectionSpacing(14)
    }

    private func load() async {
        let requested = key, current = model.connectionGeneration
        guard loaded != requested else { return }
        do {
            let result = try await model.insights(asOf: day)
            guard !Task.isCancelled, requested == key else { return }
            insights = result
            generation = current
            loaded = requested
        } catch {
            if Task.isCancelled || requested != key { return }
            if case APIError.cancelled = error { return }
            insights = nil
        }
    }
}

private enum InsightState {
    static func symbol(_ state: String) -> String {
        switch state {
        case "recover": return "bed.double.fill"
        case "easy": return "tortoise.fill"
        case "steady": return "equal.circle.fill"
        case "ready": return "bolt.circle.fill"
        default: return "questionmark.circle.fill"
        }
    }
    static func color(_ state: String) -> Color {
        switch state {
        case "recover": return .red
        case "easy": return .orange
        case "steady": return .blue
        case "ready": return .trailAccent
        default: return .secondary
        }
    }
}

private struct TrendMark: View {
    let trend: String?
    var body: some View {
        switch trend {
        case "better": mark("Better", "checkmark.circle.fill", .trailAccent)
        case "worse": mark("Worse", "exclamationmark.triangle.fill", .orange)
        case "steady": mark("Steady", "equal.circle", .secondary)
        default: EmptyView()
        }
    }
    private func mark(_ text: String, _ symbol: String, _ color: Color) -> some View {
        HStack(spacing: 4) {
            Image(systemName: symbol).accessibilityHidden(true)
            Text(text)
        }.font(.caption.weight(.semibold)).foregroundStyle(color)
    }
}

/// The normal range as a band, with a marker at the recent average.
private struct RangeBar: View {
    let title, unit, spoken: String
    let digits: Int
    let reading: Insights.Reading

    var body: some View {
        if let average = reading.average, let low = reading.normalLow, let high = reading.normalHigh, high >= low {
            VStack(alignment: .leading, spacing: 6) {
                Text(title).font(.subheadline.weight(.semibold))
                Text(headline(average)).font(.subheadline)
                band(average: average, low: low, high: high)
                Text("Normal \(number(low))–\(number(high)) \(unit)").font(.caption).foregroundStyle(.secondary)
            }
            .padding(.vertical, 3)
            .accessibilityElement(children: .ignore)
            .accessibilityLabel(label(average: average, low: low, high: high))
        }
    }

    private var place: String? { reading.position.map { $0 == "within" ? "inside" : $0 } }

    private func headline(_ average: Double) -> String {
        let text = "\(reading.averageNights)-night average \(number(average)) \(unit)"
        guard let place else { return text }
        return text + ", \(place) normal"
    }

    private func label(average: Double, low: Double, high: Double) -> String {
        let start = "\(title): \(reading.averageNights)-night average \(number(average)) \(spoken)"
        let middle = place.map { ", \($0) your normal range of " } ?? ", normal range "
        return start + middle + "\(number(low)) to \(number(high))"
    }

    private func band(average: Double, low: Double, high: Double) -> some View {
        let padding = max(1, (high - low) * 0.75)
        let start = min(low, average) - padding
        let span = max(high, average) + padding - start
        return GeometryReader { area in
            let scale = area.size.width / CGFloat(span)
            ZStack(alignment: .leading) {
                Capsule().fill(Color.secondary.opacity(0.2)).frame(height: 8)
                Capsule().fill(Color.trailAccent.opacity(0.45))
                    .frame(width: max(8, CGFloat(high - low) * scale), height: 8)
                    .offset(x: CGFloat(low - start) * scale)
                Capsule().fill(Color.primary).frame(width: 5, height: 18)
                    .offset(x: CGFloat(average - start) * scale - 2.5)
            }.frame(height: 18)
        }.frame(height: 18)
    }

    private func number(_ value: Double) -> String { value.formatted(.number.precision(.fractionLength(digits))) }
}

/// This week's load against the suggested range.
private struct LoadBar: View {
    let value, low, high: Double

    var body: some View {
        let top = max(1, high * 1.2, value * 1.05)
        GeometryReader { area in
            let scale = area.size.width / CGFloat(top)
            ZStack(alignment: .leading) {
                Rectangle().fill(Color.secondary.opacity(0.18))
                Rectangle().fill(Color.trailAccent.opacity(0.3))
                    .frame(width: max(0, CGFloat(high - low) * scale))
                    .offset(x: CGFloat(low) * scale)
                Capsule().fill(Color.trailAccent).frame(width: max(0, CGFloat(value) * scale), height: 8)
                ForEach([low, high], id: \.self) { edge in
                    Rectangle().fill(Color.trailAccent).frame(width: 2).offset(x: CGFloat(edge) * scale - 1)
                }
            }
            .frame(width: area.size.width, alignment: .leading)
            .clipShape(RoundedRectangle(cornerRadius: 4))
        }
        .frame(height: 20)
        .accessibilityElement()
        .accessibilityLabel("Load so far \(Int(value.rounded())), suggested range \(Int(low.rounded())) to \(Int(high.rounded()))")
    }
}
