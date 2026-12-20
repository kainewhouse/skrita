import SwiftUI
import Charts
import SkritaCore

struct GarminTrendsView: View {
    @EnvironmentObject private var model: LibraryModel
    @State private var end = Calendar.current.startOfDay(for: Date())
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
    private var key: String { ActivitySearchQuery.day(end, in: .current) }
    private func day(_ index: Int) -> Date {
        Calendar.current.date(byAdding: .day, value: index - 28, to: end) ?? end
    }

    var body: some View {
        List {
            Section {
                HStack {
                    Button { shift(-28) } label: { Image(systemName: "chevron.left").frame(width: 36, height: 44) }
                        .accessibilityLabel("Previous 28 days")
                    Spacer()
                    Text("\(day(1).formatted(.dateTime.month(.abbreviated).day())) – \(end.formatted(date: .abbreviated, time: .omitted))")
                        .font(.subheadline.bold()).multilineTextAlignment(.center)
                    Spacer()
                    Button { shift(28) } label: { Image(systemName: "chevron.right").frame(width: 36, height: 44) }
                        .accessibilityLabel("Next 28 days").disabled(Calendar.current.isDateInToday(end))
                }.buttonStyle(.borderless).tint(Color.trailMint).foregroundStyle(.white)
                    .listRowBackground(ContourBackground())
            } footer: {
                Text("28-day averages · Tap a bar to compare that day across all charts.")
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
                    Text("\(data.count)/28 days").font(.caption).foregroundStyle(.secondary)
                }
            }
            if let data, let mean = data.mean {
                Text(item.reading(mean)).font(.system(.title2, design: .rounded, weight: .bold))
                if let prior = data.previousMean {
                    Text("\(item.reading(mean - prior, signed: true)) vs previous 28 days (\(data.previousCount) recorded)")
                        .font(.caption).foregroundStyle(.secondary)
                }
                Chart {
                    RuleMark(y: .value("Mean", item.value(mean))).foregroundStyle(.secondary)
                        .lineStyle(.init(dash: [4, 3]))
                    ForEach(Array(data.values.enumerated()), id: \.offset) { index, sample in
                        if let sample {
                            BarMark(x: .value("Day", index + 1), y: .value(item.title, item.value(sample)))
                                .foregroundStyle(item.color.opacity(selected == nil || selected == index + 1 ? 1 : 0.48))
                                .cornerRadius(3)
                        }
                    }
                    if let selected {
                        RuleMark(x: .value("Selected day", selected)).foregroundStyle(.primary)
                    }
                }
                .chartXScale(domain: 0...29)
                .chartXAxis {
                    AxisMarks(values: [1, 8, 15, 22]) { mark in
                        if let n = mark.as(Int.self) {
                            AxisValueLabel { Text(day(n).formatted(.dateTime.month(.abbreviated).day())) }
                        }
                    }
                }
                .chartGesture { proxy in
                    SpatialTapGesture().onEnded { tap in
                        guard let n: Int = proxy.value(atX: tap.location.x), (1...28).contains(n) else { return }
                        selected = selected == n ? nil : n
                    }
                }
                .frame(height: 145)
                .accessibilityIdentifier(item.id == "resting_heart_rate" ? "garminTrendsChart" : "garminTrendsChart_\(item.id)")
                if let selected, data.values.indices.contains(selected - 1) {
                    LabeledContent(day(selected).formatted(date: .abbreviated, time: .omitted),
                                   value: data.values[selected - 1].map { item.reading($0) } ?? "No reading")
                        .font(.subheadline.bold())
                }
            } else {
                Text("No readings for these days.").font(.subheadline).foregroundStyle(.secondary)
            }
        }.padding(.vertical, 5)
    }

    private func shift(_ days: Int) {
        if let candidate = Calendar.current.date(byAdding: .day, value: days, to: end) {
            end = min(candidate, Calendar.current.startOfDay(for: Date()))
        }
    }
    private func load() async {
        let generation = model.connectionGeneration, requested = key
        trends = nil; error = nil; selected = nil
        guard let client = model.segmentClient else { error = "Connect to your library to see Garmin trends."; return }
        do {
            let result = try await client.garminTrends(end: requested)
            guard generation == model.connectionGeneration, requested == key else { return }
            trends = result
        } catch { if generation == model.connectionGeneration, requested == key { self.error = model.describe(error) } }
    }
}
