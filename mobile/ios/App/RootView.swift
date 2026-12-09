import SwiftUI
import Charts
import UniformTypeIdentifiers
import SkritaCore

struct RootView: View {
    @EnvironmentObject var model: LibraryModel
    var body: some View {
        TabView {
            NavigationStack { ActivitiesView() }
                .tabItem { Label("Activities", systemImage: "figure.run") }
            NavigationStack { RecordsView() }
                .tabItem { Label("Records", systemImage: "chart.bar") }
            NavigationStack { TrainingView() }
                .tabItem { Label("Training", systemImage: "chart.xyaxis.line") }
            NavigationStack { SegmentsView() }
                .tabItem { Label("Segments", systemImage: "point.topleft.down.to.point.bottomright.curvepath") }
            NavigationStack { ConnectionView() }
                .tabItem { Label("Settings", systemImage: "gearshape") }
        }
        .tint(.teal)
    }
}

struct ConnectionBanner: View {
    @EnvironmentObject var model: LibraryModel
    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Label(model.message, systemImage: model.isDemo ? "sparkles" : "externaldrive.connected.to.line.below")
                .font(.headline).accessibilityIdentifier("connectionState")
            if model.isDemo {
                Text("Three fictional rides to explore the app.").font(.caption).foregroundStyle(.secondary)
            } else if let saved = model.snapshot?.savedAt {
                Text("Last refreshed \(saved.formatted(date: .abbreviated, time: .shortened))")
                    .font(.caption).foregroundStyle(.secondary)
            }
            if let error = model.error { Text(error).font(.caption).foregroundStyle(.orange) }
            if model.isRefreshing { ProgressView("Refreshing") }
        }
        .padding(.vertical, 4)
    }
}

struct ActivitiesView: View {
    @EnvironmentObject var model: LibraryModel
    @State private var importing = false
    var body: some View {
        List {
            Section { ConnectionBanner() }
            if let snapshot = model.snapshot {
                Section("\(snapshot.library.activities.count) activities") {
                    ForEach(snapshot.library.activities) { activity in
                        NavigationLink { ActivityView(activity: activity) } label: {
                            VStack(alignment: .leading, spacing: 5) {
                                Text(activity.name).font(.headline)
                                Text("\(sportName(activity.sport)) · \(activity.startDate?.formatted(date: .abbreviated, time: .omitted) ?? "Date unavailable")")
                                    .font(.caption).foregroundStyle(.secondary)
                                if let metrics = activity.analysis?.metrics {
                                    Text("\(distance(metrics["distance_m"]?.value)) · \(duration(metrics["elapsed_s"]?.value))")
                                        .font(.subheadline).monospacedDigit()
                                } else { Text("Processing pending").font(.caption) }
                            }.padding(.vertical, 3)
                        }
                    }
                }
                if snapshot.truncated { Text("Showing the most recent 5,000 activities.").font(.caption) }
            } else { ContentUnavailableView("No library loaded", systemImage: "figure.run", description: Text("Connect in Settings or explore the demo.")) }
        }
        .navigationTitle("Activities")
        .refreshable { await model.refresh() }
        .toolbar {
            if !model.isDemo {
                Button { importing = true } label: { Label("Import file", systemImage: "square.and.arrow.down") }
            }
        }
        .fileImporter(isPresented: $importing, allowedContentTypes: [.data], allowsMultipleSelection: false) { result in
            if case .success(let urls) = result, let url = urls.first { Task { await model.importFile(url) } }
        }
    }
}

struct ActivityView: View {
    let activity: ActivitySummary
    var body: some View {
        List {
            Section {
                LabeledContent("Sport", value: sportName(activity.sport))
                if let date = activity.startDate { LabeledContent("Started", value: date.formatted()) }
            }
            if let analysis = activity.analysis {
                Section("Recording") {
                    metric("Distance", key: "distance_m", metrics: analysis.metrics, format: distance)
                    metric("Elapsed", key: "elapsed_s", metrics: analysis.metrics, format: duration)
                    metric("Timer", key: "timer_s", metrics: analysis.metrics, format: duration)
                    metric("Heart rate", key: "average_heart_rate_bpm", metrics: analysis.metrics, format: { number($0, suffix: "bpm") })
                    metric("Power", key: "average_power_w", metrics: analysis.metrics, format: { number($0, suffix: "W") })
                }
                if !analysis.warnings.isEmpty {
                    Section("Data quality") { ForEach(analysis.warnings, id: \.self) { Text($0.replacingOccurrences(of: "_", with: " ")) } }
                }
            } else { Text("The server has not finished processing this activity.") }
        }.navigationTitle(activity.name).navigationBarTitleDisplayMode(.inline)
    }

    @ViewBuilder private func metric(_ name: String, key: String, metrics: [String: Metric], format: (Double?) -> String) -> some View {
        if let metric = metrics[key] {
            VStack(alignment: .leading, spacing: 4) {
                LabeledContent(name, value: format(metric.value))
                if let coverage = metric.coverage, coverage < 0.99 {
                    Text("\(Int(coverage * 100))% data coverage").font(.caption).foregroundStyle(.secondary)
                }
            }
        }
    }
}

struct RecordsView: View {
    @EnvironmentObject var model: LibraryModel
    var body: some View {
        List {
            Section { ConnectionBanner() }
            ForEach(model.snapshot?.library.records ?? []) { record in
                VStack(alignment: .leading, spacing: 5) {
                    LabeledContent(record.kind == "power" ? "\(duration(record.target)) power" : distance(record.target),
                        value: record.kind == "power" ? number(record.value, suffix: "W") : duration(record.value))
                        .font(.headline)
                    Text("\(sportName(record.sport)) · \(record.name)").font(.caption).foregroundStyle(.secondary)
                }
            }
            if model.snapshot?.library.records.isEmpty == true {
                Text("No eligible records yet. Activities must finish processing and pass data-quality checks.")
            }
        }.navigationTitle("Records").refreshable { await model.refresh() }
    }
}

struct TrainingView: View {
    @EnvironmentObject var model: LibraryModel
    var body: some View {
        List {
            Section { ConnectionBanner() }
            if let series = model.snapshot?.library.training {
                Section("Training trends") {
                    Chart(Array(series.days.enumerated()), id: \.element.id) { index, day in
                        if let fitness = day.fitness {
                            LineMark(x: .value("Day", index), y: .value("Load", fitness))
                                .foregroundStyle(by: .value("Series", "Fitness"))
                        }
                        if let fatigue = day.fatigue {
                            LineMark(x: .value("Day", index), y: .value("Load", fatigue))
                                .foregroundStyle(by: .value("Series", "Fatigue"))
                        }
                    }.chartXAxis(.hidden).frame(height: 200).accessibilityIdentifier("trainingChart")
                    if let first = series.days.first, let last = series.days.last {
                        Text("\(first.date) – \(last.date) · \(series.timezone)").font(.caption).foregroundStyle(.secondary)
                        LabeledContent("Fitness", value: number(last.fitness, suffix: ""))
                        LabeledContent("Fatigue", value: number(last.fatigue, suffix: ""))
                        LabeledContent("Form", value: number(last.form, suffix: ""))
                        if last.flags.contains("warm_up") { Text("The trend is still warming up from the start of your imported history.").font(.caption) }
                        if last.flags.contains("history_incomplete") { Text("Some activities have no usable heart-rate load. Trends carry prior values across incomplete days.").font(.caption) }
                    }
                    Text("Heart-rate zone load with \(Int(series.fitnessDays))-day and \(Int(series.fatigueDays))-day averages.")
                        .font(.caption).foregroundStyle(.secondary)
                }
                Section("Recent activity days") {
                    ForEach(Array(series.days.filter { $0.activityCount > 0 }.suffix(30).reversed())) { day in
                        VStack(alignment: .leading, spacing: 4) {
                            LabeledContent(day.date, value: number(day.load, suffix: "load"))
                            if day.incompleteActivityCount > 0 {
                                Text("\(day.incompleteActivityCount) activities need heart-rate settings, data, or processing.").font(.caption)
                            }
                        }
                    }
                }
            } else {
                Text("Training trends will appear when your library supports heart-rate load. Add dated heart-rate settings to calculate load from your recordings.")
            }
        }.navigationTitle("Training").refreshable { await model.refresh() }
    }
}

struct SegmentsView: View {
    @EnvironmentObject var model: LibraryModel
    var body: some View {
        List {
            Section { ConnectionBanner() }
            ForEach(model.snapshot?.library.segments ?? []) { segment in
                NavigationLink { SegmentView(segment: segment) } label: {
                    VStack(alignment: .leading, spacing: 5) {
                        Text(segment.name).font(.headline)
                        Text("\(distance(segment.distanceM)) · \(sportName(segment.sport))").font(.caption).foregroundStyle(.secondary)
                    }
                }
            }
        }.navigationTitle("Segments").refreshable { await model.refresh() }
    }
}

struct SegmentView: View {
    @EnvironmentObject var model: LibraryModel
    let segment: SegmentSummary
    @State private var efforts: [SegmentEffort] = []
    @State private var message: String?
    var body: some View {
        List {
            Text("Personal segment · \(distance(segment.distanceM))")
            Text("Matching is provisional and still needs validation with real recordings.").font(.caption).foregroundStyle(.secondary)
            if let message { Text(message) }
            ForEach(efforts) { effort in
                VStack(alignment: .leading, spacing: 4) {
                    LabeledContent(effort.activityName, value: duration(effort.elapsedS))
                    Text("Boundary timing uncertainty: \(String(format: "%.1f", effort.uncertaintyS)) s").font(.caption)
                    if effort.excluded == 1 { Text("Excluded from records").font(.caption) }
                    else if effort.eligible == 0 { Text("Needs review").font(.caption) }
                }
            }
        }.navigationTitle(segment.name).task {
            if model.isDemo { message = "Connect to a library to load effort history."; return }
            do { efforts = try await model.efforts(segment) }
            catch { message = "Effort history requires a working connection. Pull to refresh the library and try again." }
        }
    }
}

struct ConnectionView: View {
    @EnvironmentObject var model: LibraryModel
    @State private var url = ""
    @State private var token = ""
    var body: some View {
        Form {
            Section { ConnectionBanner() }
            Section("Connect your library") {
                TextField("https://your-library.example", text: $url)
                    .keyboardType(.URL).textInputAutocapitalization(.never).autocorrectionDisabled()
                    .accessibilityIdentifier("serverURL")
                SecureField("Library access token", text: $token)
                    .textInputAutocapitalization(.never).autocorrectionDisabled()
                    .accessibilityIdentifier("serverToken")
                Button("Connect") {
                    Task { await model.connect(url: url, token: token); token = "" }
                }.disabled(model.isRefreshing || url.isEmpty).accessibilityIdentifier("connectButton")
                Text("Use your private server's HTTPS address and access token. Your Garmin password is never needed here.")
                    .font(.caption).foregroundStyle(.secondary)
            }
            if let status = model.snapshot?.library.status {
                Section("Processing") {
                    LabeledContent("Activities", value: String(status.activities))
                    LabeledContent("Awaiting analysis", value: String(status.pendingAnalysis))
                    LabeledContent("Failed jobs", value: String(status.jobs["failed"] ?? 0))
                    Text("Garmin sync: \(status.garmin.state.replacingOccurrences(of: "_", with: " "))")
                    if let detail = status.garmin.lastError ?? status.garmin.lastSuccess.map({ "Last successful check: \($0)" }) ?? status.garmin.reason {
                        Text(detail).font(.caption).foregroundStyle(.secondary)
                    }
                    if model.snapshot?.library.capabilities.features.contains("garmin_sync_now") == true, status.garmin.state != "not_connected" {
                        Button("Sync Garmin now") { Task { await model.syncGarmin() } }.disabled(model.isDemo)
                    }
                    Button("Refresh library") { Task { await model.refresh() } }.disabled(model.isDemo || model.isRefreshing)
                }
            }
            Section {
                Button("Disconnect and use fictional demo", role: .destructive) { Task { await model.useDemo(); token = ""; url = "" } }
                Text("Disconnect removes this phone's saved access token and cached library. Your server's originals remain stored.")
                    .font(.caption).foregroundStyle(.secondary)
            }
        }.navigationTitle("Settings").onAppear { url = model.endpoint }
    }
}

private func sportName(_ sport: String) -> String { sport.replacingOccurrences(of: "_", with: " ").capitalized }
private func distance(_ value: Double?) -> String { value.map { String(format: "%.2f km", $0 / 1000) } ?? "Unknown" }
private func number(_ value: Double?, suffix: String) -> String { value.map { String(format: "%.0f %@", $0, suffix) } ?? "Unknown" }
private func duration(_ value: Double?) -> String {
    guard let value else { return "Unknown" }
    let seconds = max(0, Int(value.rounded()))
    if seconds >= 3600 { return "\(seconds / 3600)h \((seconds % 3600) / 60)m" }
    return "\(seconds / 60)m \(seconds % 60)s"
}
