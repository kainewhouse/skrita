import SwiftUI
import Charts
import SkritaCore

struct GarminTrendsView: View {
    @EnvironmentObject private var model: LibraryModel
    @State private var end = Calendar.current.startOfDay(for: Date())
    @State private var metric = "resting_heart_rate"
    @State private var trends: GarminTrends?
    @State private var selected: Int?
    private func day(_ index: Int) -> Date {
        Calendar.current.date(byAdding: .day, value: index - 28, to: end) ?? end
    }
    private var dataset: String {
        if metric.hasPrefix("sleep") { return "sleep-summaries" }
        return metric == "hrv" ? "hrv-summaries" : "daily-summaries"
    }
    @State private var error: String?
    private let options: [(String, String, String)] = [
        ("resting_heart_rate", "Resting heart rate", "bpm"),
        ("body_battery", "Body Battery", ""),
        ("stress", "Stress", ""),
        ("steps", "Steps", "steps"),
        ("sleep_seconds", "Sleep", "hours"),
        ("sleep_score", "Sleep score", ""),
        ("hrv", "Overnight HRV", "ms")
    ]
    private var key: String { ActivitySearchQuery.day(end, in: .current) }
    private var choice: (String, String, String) { options.first { $0.0 == metric } ?? options[0] }
    private func value(_ number: Double) -> Double { metric == "sleep_seconds" ? number / 3600 : number }
    var body: some View {
        List {
            Section {
                VStack(alignment: .leading, spacing: 8) {
                    Text(choice.1).font(.headline)
                    if let data = trends?.metrics[metric], let mean = data.mean {
                        Text(String(format: "%.1f %@", value(mean), choice.2))
                            .font(.system(.largeTitle, design: .rounded, weight: .bold)).foregroundStyle(Color.trailMint)
                        Text("28-day average · \(data.count) days recorded").font(.subheadline)
                    } else { Text("28 days of Garmin measurements").font(.subheadline) }
                }.foregroundStyle(.white).padding(.vertical, 12).listRowBackground(ContourBackground())
                HStack {
                    Button { shift(-28) } label: { Image(systemName: "chevron.left") }.accessibilityLabel("Previous 28 days")
                    Spacer()
                    Text("\(day(1).formatted(.dateTime.month(.abbreviated).day())) – \(end.formatted(date: .abbreviated, time: .omitted))").font(.subheadline.weight(.medium))
                    Spacer()
                    Button { shift(28) } label: { Image(systemName: "chevron.right") }.accessibilityLabel("Next 28 days")
                        .disabled(Calendar.current.isDateInToday(end))
                }.buttonStyle(.borderless)
                Picker("Measurement", selection: $metric) {
                    ForEach(options, id: \.0) { option in Text(option.1).tag(option.0) }
                }.accessibilityIdentifier("garminTrendsMetric")
            }
            if let trends, let data = trends.metrics[metric] {
                Section(choice.1) {
                    if let mean = data.mean {
                        if let prior = data.previousMean {
                            let difference = value(mean) - value(prior)
                            Text(String(format: "%+.1f %@ vs previous 28 days (%d days recorded)", difference, choice.2, data.previousCount))
                                .font(.subheadline).foregroundStyle(.secondary)
                        }
                        if let selected, data.values.indices.contains(selected - 1) {
                            LabeledContent(day(selected).formatted(date: .abbreviated, time: .omitted),
                                value: data.values[selected - 1].map { String(format: "%.1f %@", value($0), choice.2) } ?? "No reading")
                        } else { Text("Slide along the chart for a daily reading.").font(.caption).foregroundStyle(.secondary) }
                        Chart {
                            RuleMark(y: .value("Mean", value(mean))).foregroundStyle(.secondary).lineStyle(.init(dash: [4, 3]))
                            ForEach(Array(data.values.enumerated()), id: \.offset) { index, valueAtDay in
                                if let valueAtDay {
                                    BarMark(x: .value("Day", index + 1), y: .value(choice.1, value(valueAtDay)))
                                        .foregroundStyle(selected == index + 1 ? Color.orange : Color.trailAccent).cornerRadius(3)
                                }
                            }
                        }.chartXScale(domain: 0...29).chartXSelection(value: $selected)
                        .chartXAxis {
                            AxisMarks(values: [1, 8, 15, 22]) { mark in
                                if let n = mark.as(Int.self) {
                                    AxisValueLabel { Text(day(n).formatted(.dateTime.month(.abbreviated).day())) }
                                }
                            }
                        }.frame(height: 180).accessibilityIdentifier("garminTrendsChart")
                    } else { Text("No recorded values for these days.").foregroundStyle(.secondary) }
                }
                Section {
                    Text("Days follow Garmin’s calendar. Averages use recorded days only. Today may still be incomplete.")
                    Text("Archive data refreshes periodically and older history may still be loading.")
                    if let latest = trends.fetchedAt[dataset].flatMap(APIJSON.date) {
                        Text("Last checked \(latest.formatted(date: .abbreviated, time: .shortened))")
                    }
                    if metric == "body_battery" { Text("Each bar uses the last Body Battery reading available for that day.") }
                }.font(.caption).foregroundStyle(.secondary)
            } else if let error { Section { Text(error); Button("Retry") { Task { await load() } } } }
            else { ProgressView("Loading Garmin trends") }
        }.navigationTitle("Garmin trends")
            .task(id: "\(model.connectionGeneration)|\(key)") { await load() }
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
