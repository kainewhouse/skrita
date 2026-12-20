import SwiftUI
import Charts
import SkritaCore

struct TrainingHistory: View {
    enum Mode { case training, fitness, load }
    @EnvironmentObject private var model: LibraryModel
    let sport: String?
    let mode: Mode
    @State private var window = HistoryWindow()
    @State private var result: TrainingSeries?
    @State private var loadedKey = ""
    @State private var error: String?
    private var key: String { "\(model.connectionGeneration)|\(model.snapshot?.savedAt.timeIntervalSince1970 ?? 0)|\(window.key)|\(sport ?? "")" }
    private var demo: Bool { model.isDemo }
    private var cached: [TrainingDay] {
        guard sport == nil, let days = model.snapshot?.library.training?.days else { return [] }
        if demo { return Array(days.suffix(28)) }
        guard let start = window.startKey, let first = days.first, let last = days.last,
              first.date <= start, last.date >= window.endKey else { return [] }
        let end = window.endKey
        return days.filter { $0.date >= start && $0.date <= end }
    }

    var body: some View {
        let series = loadedKey == key ? result : nil
        let days = series?.days ?? cached
        Section(mode == .load ? "Training load" : "Training trends") {
            if !demo { HistoryWindowControl(window: $window, identifier: "trainingRange") }
            if let first = days.first, let last = days.last {
                if mode == .load {
                    LoadHistory(days: days)
                } else {
                    HStack {
                        stat("Fitness", number(last.fitness, suffix: ""))
                        stat("Fatigue", number(last.fatigue, suffix: ""))
                        stat("Form", number(last.form, suffix: ""))
                    }
                    let stride = max(1, (days.count + 239) / 240)
                    let sampled = days.enumerated().compactMap { i, day -> TrainingTrendChart.Day? in
                        guard i == 0 || (days.count - i - 1) % stride == 0 else { return nil }
                        return .init(day.date, fitness: day.fitness, fatigue: day.fatigue, form: day.form, load: day.load)
                    }
                    TrainingTrendChart(days: sampled, showsForm: mode == .fitness)
                        .id(window.key).accessibilityIdentifier(mode == .fitness ? "fitnessChart" : "trainingChart")
                    if stride > 1 { Text("Showing one reading every \(stride) days and both endpoints.").font(.caption) }
                    if let a = first.fitness, let b = last.fitness {
                        LabeledContent("Fitness change", value: String(format: "%+.1f", b - a))
                    }
                    if last.flags.contains("warm_up") { Text("The trend is still warming up from the start of your imported history.").font(.caption) }
                    if last.flags.contains("history_incomplete") { Text("Some activities have no usable heart-rate load. Trends carry prior values across incomplete days.").font(.caption) }
                    if let config = series ?? model.snapshot?.library.training {
                        Text("Heart-rate zone load with \(Int(config.fitnessDays))-day and \(Int(config.fatigueDays))-day averages. Form uses yesterday’s fitness minus fatigue.").font(.caption).foregroundStyle(.secondary)
                    }
                }
                Text("\(first.date) – \(last.date) · \(series?.timezone ?? model.snapshot?.library.training?.timezone ?? "")")
                    .font(.caption).foregroundStyle(.secondary)
            } else if error == nil { ProgressView("Loading history") }
            if let error { Text(error).font(.caption); Button("Retry") { Task { await load() } } }
        }
        .task(id: key) { await load() }
        if mode == .training && !days.isEmpty {
            Section("Most recent activity days in range") {
                ForEach(Array(days.filter { $0.activityCount > 0 }.suffix(30).reversed())) { day in
                    VStack(alignment: .leading, spacing: 4) {
                        LabeledContent(day.date, value: number(day.load, suffix: "load"))
                        if day.incompleteActivityCount > 0 {
                            Text("\(day.incompleteActivityCount) activities need heart-rate settings, data, or processing.").font(.caption)
                        }
                    }
                }
            }
        }
    }

    private func load() async {
        let requested = key
        error = nil
        guard !demo, cached.isEmpty, let client = model.segmentClient else { return }
        do {
            let value = try await client.trainingSeries(start: window.startKey, end: window.endKey, sport: sport)
            guard !Task.isCancelled, requested == key else { return }
            result = value
            loadedKey = requested
        } catch { if !Task.isCancelled, requested == key { self.error = model.describe(error) } }
    }
}

private struct LoadHistory: View {
    let days: [TrainingDay]
    struct Period: Identifiable {
        let id: String
        let total: Double
        let partial: Bool
    }
    var body: some View {
        let size = days.count <= 42 ? 1 : days.count <= 370 ? 7 : max(28, (days.count + 51) / 52)
        let buckets = stride(from: 0, to: days.count, by: size).map { offset in
            let part = days[offset..<min(days.count, offset + size)]
            return Period(id: days[offset].date, total: part.reduce(0) { $0 + $1.knownLoad },
                          partial: part.count < size || part.contains { $0.load == nil })
        }
        Chart(Array(buckets.enumerated()), id: \.offset) { index, bucket in
            BarMark(x: .value("Period", index), y: .value("Known load", bucket.total))
                .foregroundStyle(Color.trailAccent.opacity(bucket.partial ? 0.45 : 1)).cornerRadius(2)
        }
        .chartXAxis { weekAxis(buckets.map(\.id)) }
        .frame(height: 190).accessibilityIdentifier("weeklyLoadChart")
        Text("Recorded load per \(size == 1 ? "day" : "\(size) days"). Lighter bars mark partial periods or missing data.")
            .font(.caption).foregroundStyle(.secondary)
    }
}
