import Foundation
import Combine
import SkritaCore

@MainActor
final class LibraryModel: ObservableObject {
    @Published var snapshot: LibrarySnapshot?
    @Published var message = "Starting"
    @Published var error: String?
    @Published var isRefreshing = false
    @Published var isDemo = true
    @Published var endpoint = ""
    private var repository: LibraryRepository?
    private var client: APIClient?
    private var generation = UUID()
    private let cache: SnapshotStore
    private var started = false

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
            await refresh()
        } catch {
            self.error = friendly(error)
            message = "Reconnect in Settings"
        }
    }

    func connect(url: String, token: String) async {
        let current = UUID()
        generation = current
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
            isDemo = false
            message = "Connected"
        } catch { if generation == current { self.error = friendly(error) } }
    }

    func refresh() async {
        guard let repository, !isRefreshing else { return }
        let current = generation
        isRefreshing = true
        error = nil
        defer { if generation == current { isRefreshing = false } }
        do {
            let result = try await repository.refresh()
            guard generation == current else { return }
            snapshot = result
            message = "Connected"
        } catch {
            guard generation == current else { return }
            self.error = friendly(error)
            message = snapshot == nil ? "Library unavailable" : "Showing saved data"
        }
    }

    func useDemo() async {
        generation = UUID()
        isRefreshing = false
        repository = nil
        client = nil
        error = nil
        do {
            try KeychainStore.clear()
            try await cache.clear()
            UserDefaults.standard.removeObject(forKey: "libraryEndpoint")
            endpoint = ""
            loadDemo()
        } catch { self.error = friendly(error) }
    }

    private func loadDemo() {
        do {
            snapshot = try APIJSON.demo()
            isDemo = true
            message = "Fictional demo"
        } catch { self.error = friendly(error) }
    }

    var exportFormats: [String] { isDemo ? [] : snapshot?.library.capabilities.exportFormats ?? [] }

    func activityBundle(_ activity: ActivitySummary) async throws -> ActivityBundle {
        let current = generation
        if isDemo { return try APIJSON.demoActivity(activity.id) }
        guard let client else { throw APIError.unauthorized }
        let detail = try await client.activityDetail(activity.id)
        let features = snapshot?.library.capabilities.features ?? []
        let charts = features.contains("activity_charts") ? try await client.activityCharts(activity.id) : nil
        let training = features.contains("hr_zone_load") ? try await client.activityTraining(activity.id) : nil
        let context = features.contains("activity_context") ? try await client.activityContext(activity.id) : nil
        guard generation == current else { throw APIError.cancelled }
        return ActivityBundle(detail: detail, charts: charts, training: training, context: context)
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
