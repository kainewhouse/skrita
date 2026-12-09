import SwiftUI
import Charts
import MapKit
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
    @EnvironmentObject var model: LibraryModel
    let activity: ActivitySummary
    @State private var track: [CLLocationCoordinate2D] = []
    @State private var trackLoaded = false
    @State private var bundle: ActivityBundle?
    @State private var detailError: String?
    @State private var selectedDistance: Double?
    @State private var shared: SharedFile?
    @State private var exporting: String?
    @State private var exportError: String?
    @State private var fullMap = false

    var body: some View {
        List {
            Section { header }
                .listRowInsets(EdgeInsets())
            Section {
                LabeledContent("Sport", value: sportName(activity.sport))
                if let date = activity.startDate { LabeledContent("Started", value: date.formatted()) }
            }
            if let detailError {
                Section { Text(detailError).font(.caption); Button("Retry activity details") { Task { await loadDetails() } } }
            }
            ActivityStatsBody(activity: activity, bundle: bundle, selectedDistance: $selectedDistance)

        }
        .navigationTitle(activity.name).navigationBarTitleDisplayMode(.inline)
        .toolbar {
            ToolbarItem(placement: .topBarTrailing) {
                Menu {
                    if model.exportFormats.isEmpty {
                        Text(model.isDemo ? "Export needs a connected library" : "This server does not offer exports yet")
                    } else {
                        Menu {
                            ForEach(model.exportFormats, id: \.self) { format in
                                Button(exportLabel(format)) { Task { await export(format) } }
                            }
                        } label: { Label("Export track", systemImage: "square.and.arrow.up") }
                    }
                } label: {
                    if exporting != nil { ProgressView() } else { Image(systemName: "ellipsis.circle") }
                }
                .accessibilityLabel("Activity actions")
            }
        }
        .fullScreenCover(isPresented: $fullMap) {
            NavigationStack {
                mapContent
                    .navigationTitle("Activity map").navigationBarTitleDisplayMode(.inline)
                    .toolbar { Button("Done") { fullMap = false } }
            }
        }
        .sheet(item: $shared) { file in ShareSheet(url: file.url) }
        .alert("Export failed", isPresented: Binding(get: { exportError != nil }, set: { if !$0 { exportError = nil } })) {
            Button("OK", role: .cancel) {}
        } message: { Text(exportError ?? "") }
        .task(id: model.endpoint) { await loadDetails() }
    }

    /// Swipeable header: the map first; photo pages will follow it.
    @ViewBuilder private var header: some View {
        TabView {
            mapContent
                .simultaneousGesture(TapGesture().onEnded { if track.count > 1 { fullMap = true } })
                .overlay(alignment: .bottomTrailing) {
                    if track.count > 1 {
                        Button { fullMap = true } label: { Image(systemName: "arrow.up.left.and.arrow.down.right").padding(10).background(.regularMaterial, in: Circle()) }
                            .accessibilityLabel("Open full-screen map").padding()
                    }
                }

        }
        .tabViewStyle(.page(indexDisplayMode: .automatic))
        .frame(height: 300)
    }

    @ViewBuilder private var mapContent: some View {
        if track.count > 1 {
            Map(initialPosition: .automatic, interactionModes: [.pan, .zoom]) {
                if let charts = bundle?.charts {
                    ForEach(Array(trackSections(charts.points).enumerated()), id: \.offset) { _, section in
                        MapPolyline(coordinates: section).stroke(.orange, lineWidth: 4)
                    }
                }
                if let selectedCoordinate {
                    Annotation("Selected distance", coordinate: selectedCoordinate) { Circle().fill(.blue).frame(width: 16, height: 16).overlay(Circle().stroke(.white, lineWidth: 2)) }
                }
                Annotation("Start", coordinate: track[0]) { Circle().fill(.green).frame(width: 12, height: 12).overlay(Circle().stroke(.white, lineWidth: 2)) }
                Annotation("Finish", coordinate: track[track.count - 1]) { Circle().fill(.red).frame(width: 12, height: 12).overlay(Circle().stroke(.white, lineWidth: 2)) }
            }.mapStyle(.standard(elevation: .realistic, pointsOfInterest: .excludingAll))
        } else {
            ContentUnavailableView(trackLoaded ? "No GPS track" : "Loading map", systemImage: trackLoaded ? "map" : "hourglass")
        }
    }

    private func trackSections(_ points: [ActivityChartPoint]) -> [[CLLocationCoordinate2D]] {
        var sections: [[CLLocationCoordinate2D]] = []
        var current: [CLLocationCoordinate2D] = []
        var previousBlock: Int?
        for point in points {
            guard let lat = point.latitude, let lon = point.longitude else {
                if current.count > 1 { sections.append(current) }
                current = []; previousBlock = nil
                continue
            }
            if let previousBlock, previousBlock != point.block {
                if current.count > 1 { sections.append(current) }
                current = []
            }
            current.append(CLLocationCoordinate2D(latitude: lat, longitude: lon))
            previousBlock = point.block
        }
        if current.count > 1 { sections.append(current) }
        return sections
    }

    private var selectedCoordinate: CLLocationCoordinate2D? {
        guard let selectedDistance, let points = bundle?.charts?.points else { return nil }
        let nearest = points.filter { $0.distanceM != nil && $0.latitude != nil && $0.longitude != nil }
            .min { abs($0.distanceM! / 1000 - selectedDistance) < abs($1.distanceM! / 1000 - selectedDistance) }
        guard let nearest, let lat = nearest.latitude, let lon = nearest.longitude else { return nil }
        return CLLocationCoordinate2D(latitude: lat, longitude: lon)
    }

    private func loadDetails() async {
        bundle = nil; track = []; trackLoaded = false; detailError = nil; selectedDistance = nil
        do {
            let loaded = try await model.activityBundle(activity)
            try Task.checkCancellation()
            bundle = loaded
            if let points = loaded.charts?.points {
                track = points.compactMap { point in
                    guard let lat = point.latitude, let lon = point.longitude else { return nil }
                    return CLLocationCoordinate2D(latitude: lat, longitude: lon)
                }
            } else {
                let points = try await model.track(activity)
                try Task.checkCancellation()
                track = points.map { CLLocationCoordinate2D(latitude: $0.latitude, longitude: $0.longitude) }
            }
            trackLoaded = true
        } catch {
            if !Task.isCancelled { detailError = model.describe(error); trackLoaded = true }
        }
    }

    private func export(_ format: String) async {
        exporting = format
        defer { exporting = nil }
        do { shared = SharedFile(url: try await model.exportFile(activity, format: format)) }
        catch { exportError = model.describe(error) }
    }

    private func exportLabel(_ format: String) -> String {
        switch format {
        case "gpx": return "GPX"
        case "tcx": return "TCX (Garmin training)"
        case "original": return "Original file"
        case "kml": return "KML (Google Earth)"
        case "geojson": return "GeoJSON"
        case "csv": return "CSV (all samples)"
        default: return format.uppercased()
        }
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
func distance(_ value: Double?) -> String { value.map { String(format: "%.2f km", $0 / 1000) } ?? "Unknown" }
func number(_ value: Double?, suffix: String) -> String { value.map { String(format: "%.0f %@", $0, suffix) } ?? "Unknown" }
func duration(_ value: Double?) -> String {
    guard let value else { return "Unknown" }
    let seconds = max(0, Int(value.rounded()))
    if seconds >= 3600 { return "\(seconds / 3600)h \((seconds % 3600) / 60)m" }
    return "\(seconds / 60)m \(seconds % 60)s"
}

struct SharedFile: Identifiable { let url: URL; var id: URL { url } }

/// The system share sheet (Save to Files, AirDrop, other apps).
struct ShareSheet: UIViewControllerRepresentable {
    let url: URL
    func makeUIViewController(context: Context) -> UIActivityViewController {
        UIActivityViewController(activityItems: [url], applicationActivities: nil)
    }
    func updateUIViewController(_ controller: UIActivityViewController, context: Context) {}
}
