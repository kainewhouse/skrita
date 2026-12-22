import Foundation
import Combine
import SkritaCore

@MainActor
final class LibraryModel: ObservableObject {
    @Published var snapshot: LibrarySnapshot?
    @Published var message = "Starting"
    @Published var error: String?
    @Published var isRefreshing = false
    @Published var isDemo = true { didSet { HistoryWindow.isDemo = isDemo } }
    @Published var endpoint = ""
    private var repository: LibraryRepository?
    private var client: APIClient?
    private var generation = UUID()
    @Published private var displayNameOverrides: [String: (name: String, custom: Bool)] = [:]
    @Published private(set) var nameEditEpoch = 0
    private let cache: SnapshotStore
    private var started = false
    @Published private(set) var previewEpoch = UUID()
    private var previewCache: [String: ActivityPreview] = [:]
    private var previewOrder: [String] = []
    private struct PreviewWork {
        let id: UUID
        let task: Task<ActivityPreview?, Never>
        var waiters: Set<UUID>
    }
    private var previewTasks: [String: PreviewWork] = [:]
    private var activePreviewRequests = 0
    /// Photo counts/covers changed on this phone since the summaries were loaded
    /// (roadmap item 10; the rest lives in ActivityPhotos.swift).
    @Published var photoOverrides: [String: PhotoCardInfo] = [:]
    var photoClient: APIClient? { client }
    /// Bundled answers for the demo's read-only screens. Writes go through `client`, which the demo lacks.
    private let demoClient = try? APIClient.demo()
    var segmentClient: APIClient? { isDemo ? demoClient : client }
    var supportsSegmentEditor: Bool {
        !isDemo && segmentClient != nil && snapshot?.library.capabilities.features.contains("segment_editor") == true
    }
    var supportsSegmentResults: Bool {
        segmentClient != nil && snapshot?.library.capabilities.features.contains("segment_results") == true
    }
    var supportsGarminInsights: Bool {
        segmentClient != nil && snapshot?.library.capabilities.features.contains("garmin_trends") == true
    }
    var supportsInsights: Bool {
        segmentClient != nil && snapshot?.library.capabilities.features.contains("insights") == true
    }
    /// Written notes; the server's owner turns them on.
    var supportsCoach: Bool {
        supportsInsights && snapshot?.library.capabilities.features.contains("coach") == true
    }
    var supportsSessionLog: Bool {
        supportsInsights && snapshot?.library.capabilities.features.contains("session_log") == true
    }
    var supportsDiscovery: Bool {
        segmentClient != nil && snapshot?.library.capabilities.features.contains("route_discovery") == true
    }
    func segmentsDidChange() async { await refresh() }
    var photoGeneration: UUID { generation }

    // Activities list: server keyset pages when advertised, otherwise the same filters
    // over the summaries already on the phone (demo, offline cache, older servers).
    enum ListSource: Equatable { case server, saved, demo }
    @Published private(set) var query = ActivitySearchQuery()
    @Published private(set) var listed: [ActivitySummary] = []
    @Published private(set) var listTotal = 0
    @Published private(set) var listSource = ListSource.demo
    @Published private(set) var listLoading = false
    @Published private(set) var listError: String?
    @Published private(set) var listLoaded = false
    /// The filters the shown rows were loaded with.
    @Published private(set) var listedQuery: ActivitySearchQuery?
    @Published private(set) var serverSports: [SportCount] = []
    private var listCursor: String?
    private var listToken = UUID()
    var pageSize = 50
    var canLoadMore: Bool { listCursor != nil }

    /// Sports for the filter picker: the server's library-wide counts, else the saved summaries'.
    var sportChoices: [String] {
        let fromServer = serverSports.map(\.sport)
        if !fromServer.isEmpty { return fromServer }
        return LocalActivitySearch.page(snapshot?.library.activities ?? [], query: ActivitySearchQuery(), limit: 1).sports.map(\.sport)
    }

    func search(_ next: ActivitySearchQuery) async {
        query = next
        await reloadList()
    }

    /// `savedOnly` shows this phone's saved summaries without waiting for the network.
    func reloadList(savedOnly: Bool = false) async {
        let token = UUID()
        listToken = token
        listCursor = nil
        await loadPage(token: token, append: false, savedOnly: savedOnly)
    }

    /// Infinite scroll: fetch the next page once a row near the end appears.
    func loadMoreIfNeeded(after activity: ActivitySummary?) {
        guard listCursor != nil, !listLoading else { return }
        if let activity {
            guard let index = listed.firstIndex(where: { $0.id == activity.id }), index >= listed.count - 10 else { return }
        }
        let token = listToken
        listLoading = true
        Task { await loadPage(token: token, append: true) }
    }

    private var searchesServer: Bool {
        !isDemo && client != nil && snapshot?.library.capabilities.features.contains("activity_search") == true
    }

    private func loadPage(token: UUID, append: Bool, savedOnly: Bool = false) async {
        let current = generation
        let cursor = append ? listCursor : nil
        listLoading = true
        defer { if listToken == token { listLoading = false } }
        if append && cursor == nil { return }
        listError = nil
        let page: ActivitySearchPage
        let source: ListSource
        // Saved-summary pages continue locally; only server cursors go to the server.
        if searchesServer, !savedOnly, let client, cursor?.hasPrefix("local:") != true {
            do {
                page = try await client.searchActivities(query, cursor: cursor, limit: pageSize)
                source = .server
            } catch {
                guard listToken == token, generation == current, !Task.isCancelled else { return }
                // A first page falls back to this phone's saved summaries; a failed
                // later page keeps what is shown and offers a retry.
                guard !append, !(error is CancellationError) else {
                    if !(error is CancellationError) { listError = friendly(error) }
                    return
                }
                listError = "Showing saved summaries. " + friendly(error)
                page = LocalActivitySearch.page(snapshot?.library.activities ?? [], query: query, limit: pageSize)
                source = .saved
            }
        } else {
            page = LocalActivitySearch.page(snapshot?.library.activities ?? [], query: query, cursor: cursor, limit: pageSize)
            source = isDemo ? .demo : .saved
        }
        guard listToken == token, generation == current else { return }
        if append {
            let seen = Set(listed.map(\.id))
            listed += page.items.filter { !seen.contains($0.id) }
        } else {
            listed = page.items
        }
        listTotal = page.total
        listCursor = page.nextCursor
        listSource = source
        serverSports = source == .server ? page.sports : []
        listedQuery = query
        listLoaded = true
    }

    private func clearPreviews() {
        previewEpoch = UUID()
        for work in previewTasks.values { work.task.cancel() }
        previewTasks.removeAll(); previewCache.removeAll(); previewOrder.removeAll()
        photoOverrides.removeAll()
        PhotoImageCache.shared.removeAllObjects()
    }

    // Only visible cards request previews. A small bounded queue avoids a burst while scrolling.
    func preview(_ activity: ActivitySummary) async -> ActivityPreview? {
        let epoch = previewEpoch
        // The caller waits for capacity instead of treating a busy queue as an offline server.
        // This wait belongs to the card's task, so scrolling it away cancels promptly.
        while !Task.isCancelled, previewEpoch == epoch {
            if let cached = previewCache[activity.id] {
                previewOrder.removeAll { $0 == activity.id }; previewOrder.append(activity.id)
                return cached
            }
            if let work = previewTasks[activity.id] {
                return await waitForPreview(work, activityId: activity.id)
            }
            if previewTasks.count < 30 { break }
            do { try await Task.sleep(nanoseconds: 50_000_000) } catch { return nil }
        }
        guard !Task.isCancelled, previewEpoch == epoch else { return nil }
        let workId = UUID()
        let task = Task { @MainActor [weak self] () -> ActivityPreview? in
            guard let self else { return nil }
            while self.activePreviewRequests >= 3 {
                do { try await Task.sleep(nanoseconds: 50_000_000) } catch { return nil }
            }
            guard !Task.isCancelled, self.previewEpoch == epoch else { return nil }
            self.activePreviewRequests += 1
            defer { self.activePreviewRequests -= 1 }
            do {
                let result: ActivityPreview
                if self.isDemo {
                    let charts = try APIJSON.demoActivity(activity.id).charts
                    var block = -1
                    var prior: Int?
                    var points: [ActivityPreview.Point] = []
                    for point in charts?.points ?? [] {
                        guard let lat = point.latitude, let lon = point.longitude else { prior = nil; continue }
                        if prior != point.block { block += 1 }
                        prior = point.block
                        points.append(.init(sampleIndex: point.sampleIndex, block: block, latitude: lat, longitude: lon))
                    }
                    if points.count > 256 {
                        points = (0..<256).map { points[$0 * (points.count - 1) / 255] }
                    }
                    result = ActivityPreview(activityId: activity.id, previewVersion: "demo", streamHash: "demo", metadataRevision: 0,
                                             totalSamples: charts?.totalSamples ?? 0, points: points, truncated: false)
                } else {
                    guard self.snapshot?.library.capabilities.features.contains("activity_preview") == true,
                          let client = self.client else { return nil }
                    result = try await client.activityPreview(activity.id)
                }
                guard !Task.isCancelled, self.previewEpoch == epoch,
                      self.previewTasks[activity.id]?.id == workId, result.activityId == activity.id else { return nil }
                self.previewCache[activity.id] = result
                self.previewOrder.removeAll { $0 == activity.id }; self.previewOrder.append(activity.id)
                if self.previewOrder.count > 80 { self.previewCache.removeValue(forKey: self.previewOrder.removeFirst()) }
                return result
            } catch { return nil }
        }
        let work = PreviewWork(id: workId, task: task, waiters: [])
        previewTasks[activity.id] = work
        return await waitForPreview(work, activityId: activity.id)
    }

    private func waitForPreview(_ work: PreviewWork, activityId: String) async -> ActivityPreview? {
        let waiter = UUID()
        guard previewTasks[activityId]?.id == work.id else { return nil }
        previewTasks[activityId]?.waiters.insert(waiter)
        let result = await withTaskCancellationHandler {
            await work.task.value
        } onCancel: {
            Task { @MainActor [weak self] in
                self?.releasePreviewWaiter(waiter, activityId: activityId, workId: work.id)
            }
        }
        releasePreviewWaiter(waiter, activityId: activityId, workId: work.id)
        return Task.isCancelled ? nil : result
    }

    private func releasePreviewWaiter(_ waiter: UUID, activityId: String, workId: UUID) {
        guard var work = previewTasks[activityId], work.id == workId,
              work.waiters.remove(waiter) != nil else { return }
        if work.waiters.isEmpty {
            previewTasks.removeValue(forKey: activityId)
            work.task.cancel()
        } else {
            previewTasks[activityId] = work
        }
    }

    init() {
        let root = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
        cache = SnapshotStore(file: root.appendingPathComponent("Skrita/library-cache.json"))
    }

    private func makeClient(_ url: String, token: String) throws -> APIClient {
        #if targetEnvironment(simulator)
        return try APIClient(endpoint: url, token: token, allowSimulatorHTTP: true)
        #else
        return try APIClient(endpoint: url, token: token)
        #endif
    }

    func start() async {
        guard !started else { return }
        started = true
        #if DEBUG
        let arguments = ProcessInfo.processInfo.arguments
        if let index = arguments.firstIndex(of: "--uitest-page-size"), arguments.count > index + 1,
           let size = Int(arguments[index + 1]), (1...200).contains(size) { pageSize = size }
        if arguments.contains("--uitest-demo") { await useDemo(); return }
        if let index = arguments.firstIndex(of: "--uitest-server"), arguments.count > index + 1 {
            await connect(url: arguments[index + 1], token: "")
            return
        }
        #endif
        guard let saved = UserDefaults.standard.string(forKey: "libraryEndpoint") else {
            // A first-launch demo has no credential dependency. Keychain may be
            // unavailable while a device is locked, but bundled data still works.
            loadDemo()
            await reloadList()
            return
        }
        do {
            let client = try makeClient(saved, token: KeychainStore.read())
            self.client = client
            endpoint = client.endpoint.absoluteString
            isDemo = false
            let repository = LibraryRepository(client: client, cache: cache)
            self.repository = repository
            do { snapshot = try await repository.cached() }
            catch { try? await cache.clear() }
            await reloadList(savedOnly: true)
            await refresh()
        } catch {
            self.error = friendly(error)
            message = "Reconnect in Settings"
        }
    }

    func connect(url: String, token: String) async {
        let current = UUID()
        generation = current
        displayNameOverrides.removeAll()
        clearPreviews()
        isRefreshing = true
        error = nil
        defer { if generation == current { isRefreshing = false } }
        do {
            let candidate = try makeClient(url, token: token.trimmingCharacters(in: .whitespacesAndNewlines))
            let result = try await candidate.fetchSnapshot()
            guard generation == current else { return }
            try KeychainStore.save(token.trimmingCharacters(in: .whitespacesAndNewlines))
            try await cache.clear()
            let ticket = await cache.ticket()
            guard generation == current else { return }
            try await cache.save(result, ticket: ticket)
            guard generation == current else { return }
            endpoint = candidate.endpoint.absoluteString
            UserDefaults.standard.set(endpoint, forKey: "libraryEndpoint")
            client = candidate
            repository = LibraryRepository(client: candidate, cache: cache)
            snapshot = result
            clearPreviews()
            isDemo = false
            message = "Connected"
            await reloadList()
        } catch { if generation == current { self.error = friendly(error) } }
    }

    func refresh() async {
        guard let repository, !isRefreshing else { return }
        let current = generation
        let nameEpoch = nameEditEpoch
        isRefreshing = true
        error = nil
        defer { if generation == current { isRefreshing = false } }
        do {
            let result = try await repository.refresh()
            guard generation == current else { return }
            if nameEpoch == nameEditEpoch {
                snapshot = result
                displayNameOverrides.removeAll()
            } else {
                // An edit landed while a now-stale refresh was in flight.
                let updated = displayNameOverrides.reduce(result) {
                    $0.displaying($1.value.name, for: $1.key, custom: $1.value.custom)
                }
                snapshot = updated
                let ticket = await cache.ticket()
                guard generation == current else { return }
                try await cache.save(updated, ticket: ticket)
                guard generation == current else { return }
            }
            clearPreviews()
            message = "Connected"
            await reloadList()
        } catch {
            guard generation == current else { return }
            self.error = friendly(error)
            message = snapshot == nil ? "Library unavailable" : "Showing saved data"
            if !listLoaded { await reloadList(savedOnly: true) }
        }
    }

    func useDemo() async {
        let current = UUID()
        generation = current
        displayNameOverrides.removeAll()
        clearPreviews()
        isRefreshing = false
        repository = nil
        client = nil
        error = nil
        do {
            try KeychainStore.clear()
            try await cache.clear()
            guard generation == current else { return }
            UserDefaults.standard.removeObject(forKey: "libraryEndpoint")
            endpoint = ""
            loadDemo()
            clearPreviews()
            await reloadList()
        } catch {
            guard generation == current else { return }
            clearPreviews()
            self.error = friendly(error)
        }
    }

    private func loadDemo() {
        do {
            snapshot = try APIJSON.demo()
            isDemo = true
            message = "Fictional demo"
        } catch { self.error = friendly(error) }
    }

    var exportFormats: [String] { isDemo ? [] : snapshot?.library.capabilities.exportFormats ?? [] }

    var supportsDisplayNames: Bool { !isDemo && client != nil && snapshot?.library.capabilities.features.contains("display_names") == true }

    func activityMetadata(_ id: String) async throws -> ActivityMetadata {
        guard supportsDisplayNames, let client else { throw APIError.cancelled }
        let current = generation
        let result = try await client.activityMetadata(id)
        guard generation == current else { throw APIError.cancelled }
        guard result.id == id else { throw APIError.invalidResponse }
        return result
    }

    func displayName(for activity: ActivitySummary, detail: ActivityDetail? = nil) -> String {
        if let edit = displayNameOverrides[activity.id] {
            return edit.custom ? edit.name : detail?.automaticTitle ?? activity.automaticTitle ?? edit.name
        }
        if activity.nameOverridden != true, detail?.nameOverridden == false, let title = detail?.automaticTitle { return title }
        return activity.presentationName
    }

    func displayName(id: String, fallback: String) -> String {
        if let summary = activity(id: id) { return displayName(for: summary) }
        return displayNameOverrides[id]?.name ?? fallback
    }

    func activityLabel(id: String, fallback: String, sport: String) -> String {
        let name = displayName(id: id, fallback: fallback)
        let label = sportName(activity(id: id)?.presentationSport ?? sport)
        return label == name ? name : "\(label) · \(name)"
    }

    func saveActivityName(_ metadata: ActivityMetadata, name: String?) async throws {
        guard supportsDisplayNames, let client else { throw APIError.cancelled }
        guard let effective = name ?? metadata.source.name else { throw APIError.invalidResponse }
        let current = generation
        let id = metadata.id
        let ticket = await cache.ticket()
        guard generation == current else { throw APIError.cancelled }
        try await client.setActivityName(id, name: name, revision: metadata.revision)
        guard generation == current else { throw APIError.cancelled }
        displayNameOverrides[id] = (effective, name != nil)
        nameEditEpoch += 1
        if let index = listed.firstIndex(where: { $0.id == id }) {
            listed[index] = listed[index].displaying(effective, custom: name != nil)
        }
        if let updated = snapshot?.displaying(effective, for: id, custom: name != nil) {
            snapshot = updated
            do { try await cache.save(updated, ticket: ticket) }
            catch {
                guard generation == current else { throw APIError.cancelled }
                self.error = "Name saved. Refresh to update your offline copy."
            }
        }
        guard generation == current else { throw APIError.cancelled }
        // Preserve deep scroll position unless a keyword could change membership.
        if !query.terms.isEmpty { await reloadList() }
    }

    func activityBundle(_ activity: ActivitySummary) async throws -> ActivityBundle {
        let current = generation
        if isDemo { return try APIJSON.demoActivity(activity.id) }
        guard let client else { throw APIError.unauthorized }
        let detail = try await client.activityDetail(activity.id)
        let features = snapshot?.library.capabilities.features ?? []
        let charts = features.contains("activity_charts") ? try await client.activityCharts(activity.id) : nil
        let training = features.contains("hr_zone_load") ? try await client.activityTraining(activity.id) : nil
        let context = features.contains("activity_context") ? try await client.activityContext(activity.id) : nil
        let lapStats = features.contains("activity_lap_stats") ? try await client.activityLapStats(activity.id) : nil
        let power = features.contains("power_analysis") ? try await client.activityPower(activity.id) : nil
        let pace = features.contains("pace_analysis") ? try await client.activityPace(activity.id) : nil
        guard generation == current else { throw APIError.cancelled }
        return ActivityBundle(detail: detail, charts: charts, training: training, context: context, lapStats: lapStats, power: power, pace: pace)
    }

    // MARK: Training calendar (stored server results, foreground only)

    var connectionGeneration: UUID { generation }
    var supportsTrainingLog: Bool { snapshot?.library.capabilities.features.contains("training_log") == true }

    func trainingLog(year: Int, month: Int, sport: String?) async throws -> TrainingLogResponse {
        let current = generation
        guard let client = segmentClient, supportsTrainingLog else { throw APIError.unauthorized }
        let result = try await client.trainingLog(year: year, month: month, timezone: TimeZone.current.identifier, sport: sport)
        try Task.checkCancellation()
        guard generation == current else { throw APIError.cancelled }
        return result
    }

    func trainingCalendar(year: Int, sport: String?) async throws -> TrainingCalendarResponse {
        let current = generation
        guard let client = segmentClient, supportsTrainingLog else { throw APIError.unauthorized }
        let result = try await client.trainingCalendar(year: year, timezone: TimeZone.current.identifier, sport: sport)
        try Task.checkCancellation()
        guard generation == current else { throw APIError.cancelled }
        return result
    }

    // MARK: Insights (foreground reads; not cached offline)

    /// `asOf` is the day shown; the timezone is the one Home uses.
    func insights(asOf: String) async throws -> Insights {
        let current = generation
        guard let client = segmentClient, supportsInsights else { throw APIError.unauthorized }
        let result = try await client.insights(asOf: asOf, timezone: TimeZone.current.identifier)
        try Task.checkCancellation()
        guard generation == current else { throw APIError.cancelled }
        return result
    }

    func coach() async throws -> CoachState {
        let current = generation
        guard let client = segmentClient, supportsCoach else { throw APIError.unauthorized }
        let result = try await client.coach()
        guard generation == current else { throw APIError.cancelled }
        return result
    }

    func sessionLog(today: String) async throws -> SessionLog {
        let current = generation
        guard let client = segmentClient, supportsSessionLog else { throw APIError.unauthorized }
        let result = try await client.sessionLog(today: today)
        guard generation == current else { throw APIError.cancelled }
        return result
    }

    func addToLog(_ draft: SessionLogDraft) async throws { try await logWriter().addToLog(draft) }
    func deleteFromLog(_ id: String) async throws { try await logWriter().deleteFromLog(id) }
    func setAbout(_ text: String) async throws { try await logWriter().setAbout(text) }
    private func logWriter() throws -> APIClient {
        guard !isDemo, let client, supportsSessionLog else { throw APIError.unauthorized }
        return client
    }

    /// Starts a new note on the server, which writes it in the background.
    func askCoach(asOf: String) async throws -> CoachState {
        let current = generation
        guard !isDemo, let client, supportsCoach else { throw APIError.unauthorized }
        let result = try await client.askCoach(asOf: asOf, timezone: TimeZone.current.identifier, units: .saved())
        guard generation == current else { throw APIError.cancelled }
        return result
    }

    // MARK: Home cards (foreground reads; not cached offline)

    /// Demo mode uses bundled fictional values; servers must advertise `home_cards`.
    var supportsHome: Bool { isDemo || snapshot?.library.capabilities.features.contains("home_cards") == true }

    func homeCards(sport: String?) async throws -> HomeCards {
        let current = generation
        if isDemo {
            guard let cards = try APIJSON.demoHome().cards(sport: sport) else { throw APIError.invalidResponse }
            return cards
        }
        guard let client, supportsHome else { throw APIError.unauthorized }
        let cards = try await client.home(timezone: TimeZone.current.identifier, sport: sport)
        guard generation == current else { throw APIError.cancelled }
        return cards
    }

    func homeProgress(range: String, sport: String?, asOf: String? = nil) async throws -> HomeProgress {
        let current = generation
        if isDemo {
            guard let progress = try APIJSON.demoHome().progress(range: range, sport: sport) else { throw APIError.invalidResponse }
            return progress
        }
        guard let client, supportsHome else { throw APIError.unauthorized }
        let progress = try await client.progress(range: range, timezone: TimeZone.current.identifier, sport: sport, asOf: asOf)
        guard generation == current else { throw APIError.cancelled }
        return progress
    }

    /// Activities named by Home cards open only when the loaded snapshot contains them.
    func activity(id: String) -> ActivitySummary? {
        snapshot?.library.activities.first { $0.id == id }
    }

    func track(_ activity: ActivitySummary) async throws -> [TrackCoordinate] {
        guard let client else { return [] }
        return try await client.track(activity.id)
    }

    /// Download an export into a fresh temporary folder and return its file URL for sharing.
    func exportFile(_ activity: ActivitySummary, format: String) async throws -> URL {
        guard let client else { throw APIError.unauthorized }
        let file = try await client.export(activity.id, format: format)
        let folder = FileManager.default.temporaryDirectory.appendingPathComponent("exports", isDirectory: true)
        try? FileManager.default.removeItem(at: folder)
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        let url = folder.appendingPathComponent(file.filename)
        try file.data.write(to: url, options: .atomic)
        return url
    }

    func describe(_ error: Error) -> String { friendly(error) }

    func efforts(_ segment: SegmentSummary) async throws -> [SegmentEffort] {
        guard let client else { return [] }
        return try await client.segmentEfforts(segment.id)
    }

    func syncGarmin() async {
        guard let client else { error = "Connect to your library first."; return }
        do {
            try await client.requestGarminSync()
            message = "Checking Garmin for new activities"
        } catch { self.error = friendly(error) }
    }

    func importFile(_ url: URL) async {
        guard let client else { error = "Connect to your library before importing."; return }
        let current = generation
        let granted = url.startAccessingSecurityScopedResource()
        defer { if granted { url.stopAccessingSecurityScopedResource() } }
        do {
            let size = try url.resourceValues(forKeys: [.fileSizeKey]).fileSize ?? 0
            guard size > 0, size <= 100 * 1024 * 1024 else { throw APIError.tooLarge }
            // File IO stays off the UI actor; uploads are foreground-only for now.
            let bytes = try await Task.detached { try Data(contentsOf: url, options: .mappedIfSafe) }.value
            try await client.upload(bytes, filename: url.lastPathComponent)
            guard generation == current else { return }
            await refresh()
            message = "Import queued for processing"
        } catch { if generation == current { self.error = friendly(error) } }
    }

    private func friendly(_ error: Error) -> String {
        if let api = error as? APIError { return api.localizedDescription }
        if let credential = error as? CredentialError { return credential.localizedDescription }
        if error is URLError { return "Cannot reach the library. Check its server and your connection, then refresh." }
        return "The local library data could not be read or saved. Try reconnecting."
    }
}
