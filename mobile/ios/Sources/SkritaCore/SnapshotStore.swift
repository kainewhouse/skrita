import Foundation

/// The cache is disposable, scoped to one connection, and never stores a token.
public actor SnapshotStore {
    private let file: URL
    private var generation = UUID()

    public init(file: URL) { self.file = file }

    public func ticket() -> UUID { generation }

    public func load(endpoint: String) throws -> LibrarySnapshot? {
        guard FileManager.default.fileExists(atPath: file.path) else { return nil }
        let snapshot = try JSONDecoder().decode(LibrarySnapshot.self, from: Data(contentsOf: file))
        guard snapshot.schemaVersion == 1, snapshot.endpoint == endpoint else { return nil }
        return snapshot
    }

    public func save(_ snapshot: LibrarySnapshot, ticket: UUID) throws {
        guard ticket == generation else { throw APIError.cancelled }
        try FileManager.default.createDirectory(at: file.deletingLastPathComponent(), withIntermediateDirectories: true)
        let data = try JSONEncoder().encode(snapshot)
        #if os(iOS)
        try data.write(to: file, options: [.atomic, .completeFileProtectionUntilFirstUserAuthentication])
        #else
        try data.write(to: file, options: .atomic)
        #endif
        var url = file
        var values = URLResourceValues()
        values.isExcludedFromBackup = true
        try url.setResourceValues(values)
    }

    public func clear() throws {
        generation = UUID()
        if FileManager.default.fileExists(atPath: file.path) { try FileManager.default.removeItem(at: file) }
    }
}

public actor LibraryRepository {
    private let client: APIClient
    private let cache: SnapshotStore

    public init(client: APIClient, cache: SnapshotStore) {
        self.client = client
        self.cache = cache
    }

    public func cached() async throws -> LibrarySnapshot? {
        try await cache.load(endpoint: client.endpoint.absoluteString)
    }

    public func refresh() async throws -> LibrarySnapshot {
        let ticket = await cache.ticket()
        let snapshot = try await client.fetchSnapshot()
        try Task.checkCancellation()
        try await cache.save(snapshot, ticket: ticket)
        return snapshot
    }
}
