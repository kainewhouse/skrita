import SwiftUI
import Charts
import SkritaCore

struct GarminTrendsView: View {
    @EnvironmentObject private var model: LibraryModel
    @State private var window = HistoryWindow()
    @State private var trends: GarminTrends?
    @State private var selected: Int?
    @State private var error: String?

    private struct Measurement: Identifiable {
        let id, title, unit, symbol: String
        let color: Color
        func value(_ number: Double) -> Double { id == "sleep_seconds" ? number / 3600 : number }
        func reading(_ number: Double, signed: Bool = false) -> String {
            let digits = id == "steps" ? 0 : 1
            let text = value(number).formatted(.number.precision(.fractionLength(digits)))
            return (signed && number > 0 ? "+" : "") + text + (unit.isEmpty ? "" : " " + unit)
        }
    }
    private let measurements: [Measurement] = [
        .init(id: "resting_heart_rate", title: "Resting heart rate", unit: "bpm", symbol: "heart.fill", color: .pink),
        .init(id: "body_battery", title: "Body Battery", unit: "", symbol: "battery.75percent", color: .trailAccent),
        .init(id: "stress", title: "Stress", unit: "", symbol: "waveform", color: .orange),
        .init(id: "steps", title: "Steps", unit: "steps", symbol: "figure.walk", color: .blue),
        .init(id: "sleep_seconds", title: "Sleep", unit: "hours", symbol: "bed.double.fill", color: .indigo),
        .init(id: "sleep_score", title: "Sleep score", unit: "", symbol: "moon.stars.fill", color: .purple),
        .init(id: "hrv", title: "Overnight HRV", unit: "ms", symbol: "waveform.path.ecg", color: .teal)
    ]
    private var key: String { window.key }
    private var interval: String {
        switch trends?.granularity {
        case "year": return "Yearly averages"
        case "quarter": return "Quarterly averages"
        case "month": return "Monthly averages"
        case "week": return "Weekly averages"
        default: return "Daily readings"
        }
    }
    private func stamp(_ index: Int, full: Bool = false) -> String {
        guard let starts = trends?.bucketStarts, starts.indices.contains(index - 1),
              let first = APIJSON.day(starts[index - 1]) else {
            return Calendar.current.date(byAdding: .day, value: index - 28, to: window.end)?.formatted(.dateTime.month(.abbreviated).day()) ?? ""
        }
        if full {
            let label = first.formatted(date: .abbreviated, time: .omitted)
            if let ends = trends?.bucketEnds, ends.indices.contains(index - 1),
               let last = APIJSON.day(ends[index - 1]), first != last {
                return label + " – " + last.formatted(date: .abbreviated, time: .omitted)
            }
            return label
        }
        if trends?.granularity == "year" { return first.formatted(.dateTime.year()) }
        if (trends?.dayCount ?? 28) > 180 { return first.formatted(.dateTime.month(.abbreviated).year(.twoDigits)) }
        return first.formatted(.dateTime.month(.abbreviated).day())
    }

    var body: some View {
        List {
            Section {
                HistoryWindowControl(window: $window, identifier: "garminRange")
            } footer: {
                if let trends {
                    Text("\(interval) · Tap, or touch and hold then slide, to compare across charts.")
                    if window.span == "all", let first = APIJSON.day(trends.start) {
                        Text("From \(first.formatted(date: .abbreviated, time: .omitted))")
                    }
                }
            }
            if let trends {
                ForEach(measurements) { item in
                    Section { card(item, data: trends.metrics[item.id]) }
                }
                Section("About the data") {
                    Text("Averages use recorded days on Garmin’s calendar. Today may be incomplete. Body Battery uses the last available reading each day.")
                    Text("Older history may still be loading.")
                    ForEach(["daily-summaries", "sleep-summaries", "hrv-summaries"], id: \.self) { dataset in
                        if let latest = trends.fetchedAt[dataset].flatMap(APIJSON.date) {
                            LabeledContent(dataset == "daily-summaries" ? "Daily data checked" : dataset == "hrv-summaries" ? "HRV checked" : "Sleep checked",
                                           value: latest.formatted(date: .abbreviated, time: .shortened))
                        }
                    }
                }.font(.caption).foregroundStyle(.secondary)
            } else if let error {
                Section { Text(error); Button("Retry") { Task { await load() } } }
            } else { ProgressView("Loading Garmin trends") }
        }
        .listSectionSpacing(14)
        .navigationTitle("Garmin trends")
        .task(id: "\(model.connectionGeneration)|\(key)") { await load() }
    }

    private func card(_ item: Measurement, data: GarminTrends.Metric?) -> some View {
        VStack(alignment: .leading, spacing: 9) {
            HStack {
                Image(systemName: item.symbol).foregroundStyle(item.color).accessibilityHidden(true)
                Text(item.title).font(.headline)
                Spacer()
                if let data, data.count > 0 {
                    Text("\(data.count)/\(trends?.dayCount ?? 28) days").font(.caption).foregroundStyle(.secondary)
                }
            }
            if let data, let mean = data.mean {
                Text(item.reading(mean)).font(.system(.title2, design: .rounded, weight: .bold))
                if let prior = data.previousMean {
                    Text("\(item.reading(mean - prior, signed: true)) vs prior period (\(data.previousCount) recorded)")
                        .font(.caption).foregroundStyle(.secondary)
                }
                TrendPlot(values: data.values.map { $0.map(item.value) }, mean: item.value(mean),
                          title: item.title, color: item.color, daily: (trends?.granularity ?? "day") == "day",
                          label: { stamp($0) }, selected: $selected)
                    .accessibilityIdentifier(item.id == "resting_heart_rate" ? "garminTrendsChart" : "garminTrendsChart_\(item.id)")
                if let selected, data.values.indices.contains(selected - 1) {
                    LabeledContent(stamp(selected, full: true),
                                   value: data.values[selected - 1].map { item.reading($0) } ?? "No reading")
                        .font(.subheadline.bold())
                        .accessibilityElement(children: .combine)
                        .accessibilityIdentifier("garminTrendsReading_\(item.id)")
                    if let counts = data.bucketCounts, counts.indices.contains(selected - 1), trends?.granularity != "day" {
                        Text("\(counts[selected - 1]) recorded days").font(.caption).foregroundStyle(.secondary)
                    }
                }
            } else {
                Text("No readings for these days.").font(.subheadline).foregroundStyle(.secondary)
            }
        }.padding(.vertical, 5)
    }

    private func load() async {
        let generation = model.connectionGeneration, requested = key
        trends = nil; error = nil; selected = nil
        guard let client = model.segmentClient else { error = "Connect to your library to see Garmin trends."; return }
        do {
            let result = try await client.garminTrends(end: window.endKey, span: window.span)
            guard !Task.isCancelled, generation == model.connectionGeneration, requested == key else { return }
            trends = result
        } catch { if !Task.isCancelled, generation == model.connectionGeneration, requested == key { self.error = model.describe(error) } }
    }
}

private struct TrendPlot: View {
    let values: [Double?]
    let mean: Double
    let title: String
    let color: Color
    let daily: Bool
    let label: (Int) -> String
    @Binding var selected: Int?
    @State private var held = false
    @State private var plot = CGRect.zero

    private var domain: ClosedRange<Double> {
        let numbers = values.compactMap { $0 }
        let low = numbers.min() ?? 0, high = numbers.max() ?? 0
        let pad = max(0.5, (high - low) * 0.14)
        return (daily ? 0 : max(0, low - pad))...(high + pad)
    }
    private var blocks: [Int] {
        var block = 0
        return values.map { if $0 == nil { block += 1 }; return block }
    }
    var body: some View {
        let groups = blocks
        let ticks = Array(stride(from: 1, through: values.count, by: max(1, (values.count + 3) / 4)))
        Chart {
            RuleMark(y: .value("Mean", mean)).foregroundStyle(.secondary).lineStyle(.init(dash: [4, 3]))
            ForEach(values.indices, id: \.self) { index in
                if let sample = values[index] {
                    if daily {
                        BarMark(x: .value("Day", index + 1), y: .value(title, sample))
                            .foregroundStyle(color.opacity(selected == nil || selected == index + 1 ? 1 : 0.48)).cornerRadius(3)
                    } else {
                        LineMark(x: .value("Period", index + 1), y: .value(title, sample),
                                 series: .value("Block", groups[index])).foregroundStyle(color)
                        PointMark(x: .value("Period", index + 1), y: .value(title, sample))
                            .symbolSize(selected == index + 1 ? 55 : 12).foregroundStyle(color)
                    }
                }
            }
            if let selected { RuleMark(x: .value("Selected period", selected)).foregroundStyle(.primary) }
        }
        .chartXScale(domain: 0...(values.count + 1)).chartYScale(domain: domain)
        .chartXAxis {
            AxisMarks(values: ticks) { mark in
                if let n = mark.as(Int.self) { AxisValueLabel { Text(label(n)) } }
            }
        }
        // The system's hold gesture, unlike a custom drag, still lets a page scroll start on a chart.
        // Lifting the finger reports nil; keeping the last day lets it be compared across cards.
        .chartXSelection(value: Binding<Int?>(get: { selected }, set: {
            guard let n = $0 else { Task { held = false }; return }
            held = true
            if values.indices.contains(n - 1) { selected = n }
        }))
        .chartBackground { proxy in
            GeometryReader { area in
                let frame = proxy.plotFrame.map { area[$0] } ?? .zero
                Color.clear.onAppear { plot = frame }.onChange(of: frame) { _, new in plot = new }
            }
        }
        // An overlay would take the touches that the hold needs, so the tap sits on the chart itself.
        .simultaneousGesture(SpatialTapGesture().onEnded { tap in
            guard let n = period(at: tap.location.x) else { return }
            // Lifting the finger after a hold can also count as a tap; only a real tap clears.
            selected = !held && selected == n ? nil : n
        })
        .frame(height: 145)
    }

    private func period(at x: CGFloat) -> Int? {
        guard plot.width > 0, x >= plot.minX, x <= plot.maxX else { return nil }
        let n = Int(((x - plot.minX) / plot.width * CGFloat(values.count + 1)).rounded())
        return values.indices.contains(n - 1) ? n : nil
    }
}
