import SwiftUI
import Charts
import MapKit
import UniformTypeIdentifiers
import SkritaCore

struct RootView: View {
    @EnvironmentObject var model: LibraryModel
    @AppStorage(UnitSystem.defaultsKey) private var units = UnitSystem.imperial
    @State private var tab = "home"
    var body: some View {
        // Units are read when text is built, so a change rebuilds the tabs that show them.
        // UI_SPEC navigation: Home · Activities · Training · Settings; Records and Segments open from Home.
        // Explicit tags: a shared `.id` alone would also become every tab's selection value.
        TabView(selection: $tab) {
            NavigationStack { HomeView() }.id(units)
                .tabItem { Label("Home", systemImage: "house") }.tag("home")
            NavigationStack { ActivitiesView() }.id(units)
                .tabItem { Label("Activities", systemImage: "figure.run") }.tag("activities")
            NavigationStack { TrainingView() }.id(units)
                .tabItem { Label("Training", systemImage: "chart.xyaxis.line") }.tag("training")
            NavigationStack { ConnectionView() }
                .tabItem { Label("Settings", systemImage: "gearshape") }.tag("settings")
        }
    }
}

struct ConnectionBanner: View {
    @EnvironmentObject var model: LibraryModel
    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 7) {
                Circle().fill(model.isDemo ? Color.orange : model.error == nil ? .trailAccent : .orange)
                    .frame(width: 8, height: 8)
                Text(model.message).font(.subheadline.weight(.semibold)).accessibilityIdentifier("connectionState")
                Spacer(minLength: 3)
                if !model.isDemo, let saved = model.snapshot?.savedAt {
                    Text("Updated \(saved, style: .relative) ago").font(.caption).foregroundStyle(.secondary)
                        .accessibilityLabel("Last refreshed \(saved.formatted())")
                }
            }
            if let error = model.error { Text(error).font(.caption).foregroundStyle(.orange) }
            if model.isRefreshing { ProgressView("Refreshing") }
        }
        .padding(.vertical, 1)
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
    @State private var renaming = false
    @State private var creatingSegment = false
    @AppStorage("aerialActivityMap") private var aerial = false
    private var title: String { model.displayName(for: model.activity(id: activity.id) ?? activity, detail: bundle?.detail) }
    @StateObject private var photoState = ActivityPhotoState()

    var body: some View {
        List {
            Section {
                header.listRowInsets(EdgeInsets())
                if !photoState.photos.isEmpty { photoStrip.listRowInsets(EdgeInsets()) }
            }
            Section {
                HStack(spacing: 12) {
                    SportBadge(sport: bundle?.detail.displaySport ?? activity.presentationSport)
                    VStack(alignment: .leading, spacing: 5) {
                        Text(title).font(.title2.bold()).fixedSize(horizontal: false, vertical: true)
                        Text(activitySubtitle(title: title, sport: bundle?.detail.displaySport ?? activity.presentationSport, date: activity.startDate))
                            .font(.subheadline).foregroundStyle(.secondary)
                    }
                }.padding(.vertical, 5)
            }
            if let detailError {
                Section { Text(detailError).font(.caption); Button("Retry activity details") { Task { await loadDetails() } } }
            }
            ActivityStatsBody(activity: activity, bundle: bundle, selectedDistance: $selectedDistance)

        }
        .listSectionSpacing(14)
        .navigationTitle("Activity").navigationBarTitleDisplayMode(.inline)
        .toolbar {
            ToolbarItem(placement: .topBarTrailing) {
                Menu {
                    if model.supportsDisplayNames {
                        Button { renaming = true } label: { Label("Rename activity", systemImage: "pencil") }
                    }
                    if model.supportsSegmentEditor {
                        Button { creatingSegment = true } label: {
                            Label("Create segment", systemImage: "point.topleft.down.to.point.bottomright.curvepath")
                        }
                    }
                    if model.canEditPhotos {
                        Button { photoState.pickerShown = true } label: { Label("Add photos", systemImage: "photo.badge.plus") }
                        #if DEBUG
                        if ProcessInfo.processInfo.arguments.contains("--uitest-synthetic-photo") {
                            Button("Add synthetic test photo") { Task { await photoState.addSyntheticPhoto(to: activity, model: model) } }
                        }
                        #endif
                    } else if model.supportsPhotos {
                        Text("Adding photos needs a connected library")
                    }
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
        .sheet(isPresented: $creatingSegment) {
            SegmentEditorLoader(activityID: activity.id, startIndex: nil, endIndex: nil,
                                suggestedName: "", expectedHash: nil)
        }
        .sheet(isPresented: $renaming) { RenameActivity(activity: activity) }
        .sheet(item: $shared) { file in ShareSheet(url: file.url) }
        .alert("Export failed", isPresented: Binding(get: { exportError != nil }, set: { if !$0 { exportError = nil } })) {
            Button("OK", role: .cancel) {}
        } message: { Text(exportError ?? "") }
        .task(id: model.endpoint) { await loadDetails() }
        .activityPhotos(activity, state: photoState)
    }

    private var header: some View {
        mapContent
            .overlay(alignment: .bottomTrailing) {
                if track.count > 1 {
                    Button { fullMap = true } label: { Image(systemName: "arrow.up.left.and.arrow.down.right").padding(10).background(.regularMaterial, in: Circle()) }
                        .accessibilityLabel("Open full-screen map").padding()
                }
            }
            .frame(height: 320)
    }

    /// Photos sit below the map, not in a carousel with it: paging took over the map's drags
    /// and reset its camera. Tap a photo for the full-screen viewer.
    private var photoStrip: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            LazyHStack(spacing: 8) {
                ForEach(photoState.photos) { photo in
                    PhotoPage(photo: photo)
                        .frame(width: photoState.photos.count == 1 ? 240 : 160, height: 120)
                        .clipShape(RoundedRectangle(cornerRadius: 10))
                        .contentShape(Rectangle())
                        .onTapGesture { photoState.viewing = photo.id }
                        .accessibilityAddTraits(.isButton)
                }
            }.padding(.horizontal, 12).padding(.vertical, 10)
        }
        .frame(height: 140)
    }

    @ViewBuilder private var mapContent: some View {
        if track.count > 1 {
            RouteMap(points: track, sections: bundle?.charts.map { trackSections($0.points) } ?? [],
                     cursor: selectedCoordinate, open: { fullMap = true }, aerial: $aerial)
        } else {
            ContentUnavailableView(trackLoaded ? "No GPS track" : "Loading map", systemImage: trackLoaded ? "map" : "hourglass")
        }
    }

    private func trackSections(_ points: [ActivityChartPoint]) -> [[CLLocationCoordinate2D]] {
        TrackSections.split(points).map { section in
            section.compactMap { point in
                guard let lat = point.latitude, let lon = point.longitude else { return nil }
                return CLLocationCoordinate2D(latitude: lat, longitude: lon)
            }
        }
    }

    private var selectedCoordinate: CLLocationCoordinate2D? {
        guard let selectedDistance, let points = bundle?.charts?.points else { return nil }
        let units = UnitSystem.saved()
        let nearest = points.filter { $0.distanceM != nil && $0.latitude != nil && $0.longitude != nil }
            .min { abs(units.distance($0.distanceM!) - selectedDistance) < abs(units.distance($1.distanceM!) - selectedDistance) }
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
                    LabeledContent(record.kind == "power" ? "\(duration(record.target)) power" : UnitSystem.saved().targetText(record.target),
                        value: record.kind == "power" ? number(record.value, suffix: "W") : duration(record.value))
                        .font(.headline)
                    Text(model.activityLabel(id: record.activityId, fallback: record.name, sport: record.sport)).font(.caption).foregroundStyle(.secondary)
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

    private func trainingStat(_ title: String, _ value: Double?, _ color: Color) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(title).font(.subheadline).foregroundStyle(.secondary)
            Text(value.map { String(format: "%.0f", $0) } ?? "Unknown")
                .font(.system(.title2, design: .rounded, weight: .bold)).monospacedDigit()
                .foregroundStyle(color).lineLimit(1).minimumScaleFactor(0.65)
        }.frame(maxWidth: .infinity, alignment: .leading).accessibilityElement(children: .combine)
    }

    var body: some View {
        List {
            Section { ConnectionBanner() }
            Section {
                NavigationLink { TrainingLogView() } label: {
                    Label("Training log and calendar", systemImage: "calendar")
                }.accessibilityIdentifier("trainingLogLink")
                if model.supportsPace {
                    NavigationLink { PaceView() } label: { Label("Pace zones and race predictions", systemImage: "figure.run") }
                        .accessibilityIdentifier("paceLink")
                }
                if model.supportsPower {
                    NavigationLink { PowerView() } label: { Label("Power curve and FTP", systemImage: "bolt") }
                        .accessibilityIdentifier("powerLink")
                }
            }

            if let series = model.snapshot?.library.training {
                Section("Training trends") {
                    if let last = series.days.last {
                        HStack(spacing: 12) {
                            trainingStat("Fitness", last.fitness, .trailAccent)
                            trainingStat("Fatigue", last.fatigue, .orange)
                            trainingStat("Form", last.form, .primary)
                        }.padding(.vertical, 6)
                    }
                    TrainingTrendChart(days: series.days.map { .init($0.date, fitness: $0.fitness, fatigue: $0.fatigue, form: $0.form, load: $0.load) })
                        .accessibilityIdentifier("trainingChart")
                    if let first = series.days.first, let last = series.days.last {
                        Text("\(first.date) – \(last.date) · \(series.timezone)").font(.caption).foregroundStyle(.secondary)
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
            if model.supportsDiscovery {
                NavigationLink { DiscoveryView() } label: { Label("Explore routes", systemImage: "map") }
                Text("To create a segment, open an activity and choose Create segment in its ••• menu.")
                    .font(.footnote).foregroundStyle(.secondary)
            }
            ForEach(model.snapshot?.library.segments ?? []) { segment in
                NavigationLink {
                    if model.supportsSegmentResults {
                        SegmentResultsView(segmentID: segment.id, suggested: false, initialEffortID: nil)
                    } else { SegmentView(segment: segment) }
                } label: {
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
                    LabeledContent(model.displayName(id: effort.activityId, fallback: effort.activityName), value: duration(effort.elapsedS))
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
    @AppStorage(UnitSystem.defaultsKey) private var units = UnitSystem.imperial
    @State private var url = ""
    @State private var token = ""
    var body: some View {
        Form {
            Section {
                ConnectionBanner()
                let info = Bundle.main.infoDictionary
                let version = info?["CFBundleShortVersionString"] as? String ?? "—"
                let build = info?["CFBundleVersion"] as? String ?? "—"
                LabeledContent("Skrita", value: "\(version) · Build \(build)").font(.subheadline)
                    .accessibilityIdentifier("skritaVersion")
            }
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
            if model.supportsGarminInsights { GarminCoverageSection() }
            Section("Units") {
                Picker("Units", selection: $units) {
                    Text("Imperial").tag(UnitSystem.imperial)
                    Text("Metric").tag(UnitSystem.metric)
                }.pickerStyle(.segmented).accessibilityIdentifier("unitsPicker")
                Text(units == .imperial ? "Miles, feet and mph" : "Kilometers, meters and km/h")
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

func sportName(_ sport: String) -> String { sport.replacingOccurrences(of: "_", with: " ").capitalized }
func activitySubtitle(title: String, sport: String, date: Date?) -> String {
    let stamp = date?.formatted(date: .abbreviated, time: .shortened) ?? "Date unavailable"
    let label = sportName(sport)
    return title == label ? stamp : "\(label) · \(stamp)"
}
func distance(_ value: Double?) -> String { UnitSystem.saved().distanceText(value) }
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
