import Foundation

public enum APIError: Error, LocalizedError, Equatable {
    case invalidEndpoint, insecureEndpoint, unauthorized, incompatibleVersion, invalidResponse
    case http(Int), tooLarge, cancelled, unsupportedFormat

    public var errorDescription: String? {
        switch self {
        case .invalidEndpoint: return "Enter a server URL without credentials, a path, or a query."
        case .insecureEndpoint: return "A phone connection requires HTTPS and server authentication."
        case .unauthorized: return "The server rejected this access token. Reconnect in Settings."
        case .incompatibleVersion: return "This server uses an unsupported API version."
        case .invalidResponse: return "The server response could not be read."
        case .http(let code): return "The server returned HTTP \(code). Try again later."
        case .tooLarge: return "The response or recording exceeds the supported size limit."
        case .cancelled: return "The connection changed before this request completed."
        case .unsupportedFormat: return "Choose an uncompressed FIT, GPX, or TCX recording."
        }
    }
}

public protocol HTTPTransport: Sendable {
    func send(_ request: URLRequest) async throws -> (Data, HTTPURLResponse)
}

/// Disables redirects rather than forwarding a library token to another origin.
public final class URLSessionTransport: NSObject, HTTPTransport, URLSessionTaskDelegate, @unchecked Sendable {
    public override init() { super.init() }

    public func send(_ request: URLRequest) async throws -> (Data, HTTPURLResponse) {
        let config = URLSessionConfiguration.ephemeral
        config.timeoutIntervalForRequest = 30
        config.timeoutIntervalForResource = 120
        config.urlCache = nil
        config.httpCookieStorage = nil
        let session = URLSession(configuration: config, delegate: self, delegateQueue: nil)
        defer { session.finishTasksAndInvalidate() }
        let (data, response) = try await session.data(for: request)
        guard let http = response as? HTTPURLResponse else { throw APIError.invalidResponse }
        return (data, http)
    }

    public func urlSession(_ session: URLSession, task: URLSessionTask,
                           willPerformHTTPRedirection response: HTTPURLResponse,
                           newRequest request: URLRequest,
                           completionHandler: @escaping (URLRequest?) -> Void) {
        completionHandler(nil)
    }
}

public struct APIClient: Sendable {
    public let endpoint: URL
    private let token: String
    private let transport: any HTTPTransport
    private let isSimulatorLoopback: Bool

    public init(endpoint text: String, token: String, allowSimulatorHTTP: Bool = false,
                transport: any HTTPTransport = URLSessionTransport()) throws {
        guard let parts = URLComponents(string: text.trimmingCharacters(in: .whitespacesAndNewlines)),
              let url = parts.url, let host = parts.host, !host.isEmpty,
              parts.user == nil, parts.password == nil, parts.query == nil, parts.fragment == nil,
              parts.path.isEmpty || parts.path == "/" else { throw APIError.invalidEndpoint }
        let loopback = ["localhost", "127.0.0.1", "[::1]", "::1"].contains(host.lowercased())
        let simulatorHTTP = allowSimulatorHTTP && loopback && parts.scheme == "http"
        guard parts.scheme == "https" || simulatorHTTP else { throw APIError.insecureEndpoint }
        guard token.isEmpty || (token.utf8.count >= 32 && token.unicodeScalars.allSatisfy({ $0.isASCII }) && !token.contains(where: { $0.isWhitespace })) else {
            throw APIError.unauthorized
        }
        if !simulatorHTTP && token.isEmpty { throw APIError.unauthorized }
        self.endpoint = url
        self.token = token
        self.transport = transport
        self.isSimulatorLoopback = simulatorHTTP
    }

    private func request<T: Decodable>(_ path: String, query: [URLQueryItem] = []) async throws -> T {
        var parts = URLComponents(url: endpoint.appendingPathComponent(path), resolvingAgainstBaseURL: false)!
        if !query.isEmpty { parts.queryItems = query }
        var request = URLRequest(url: parts.url!)
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        if !token.isEmpty { request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization") }
        let (data, response) = try await transport.send(request)
        if response.statusCode == 401 || response.statusCode == 403 { throw APIError.unauthorized }
        guard response.statusCode == 200 else { throw APIError.http(response.statusCode) }
        guard data.count <= 20 * 1024 * 1024 else { throw APIError.tooLarge }
        do { return try APIJSON.decoder().decode(T.self, from: data) }
        catch { throw APIError.invalidResponse }
    }

    public func fetchSnapshot() async throws -> LibrarySnapshot {
        let caps: Capabilities = try await request("api/capabilities")
        guard caps.apiVersion == 1 else { throw APIError.incompatibleVersion }
        guard caps.authenticationRequired || isSimulatorLoopback else { throw APIError.insecureEndpoint }
        // Commit a cache snapshot only after all requested resources succeed.
        var activities: [ActivitySummary] = []
        var seen = Set<String>()
        var truncated = false
        for page in 0..<25 {
            try Task.checkCancellation()
            let batch: [ActivitySummary] = try await request("api/activities", query: [
                URLQueryItem(name: "limit", value: "200"), URLQueryItem(name: "offset", value: String(page * 200))
            ])
            activities.append(contentsOf: batch.filter { seen.insert($0.id).inserted })
            if batch.count < 200 { break }
            if page == 24 { truncated = true }
        }
        let records: [PersonalRecord] = try await request("api/records")
        let segments: [SegmentSummary] = try await request("api/segments")
        let status: ServerStatus = try await request("api/status")
        var training: TrainingSeries?
        if caps.features.contains("training_trends") {
            let settings: TrainingConfiguration = try await request("api/training/settings")
            guard let zone = TimeZone(identifier: settings.plan.timezone) else { throw APIError.invalidResponse }
            var calendar = Calendar(identifier: .gregorian)
            calendar.timeZone = zone
            let end = Date()
            let start = calendar.date(byAdding: .day, value: -364, to: end)!
            let formatter = DateFormatter()
            formatter.locale = Locale(identifier: "en_US_POSIX")
            formatter.timeZone = zone
            formatter.dateFormat = "yyyy-MM-dd"
            training = try await trainingSeries(start: formatter.string(from: start), end: formatter.string(from: end))
        }
        return LibrarySnapshot(endpoint: endpoint.absoluteString,
            library: WireLibrary(capabilities: caps, activities: activities, records: records, segments: segments, status: status, training: training),
            truncated: truncated)
    }

    public func trainingSeries(start: String, end: String) async throws -> TrainingSeries {
        try await request("api/training/series", query: [URLQueryItem(name: "start", value: start), URLQueryItem(name: "end", value: end)])
    }

    public func segmentEfforts(_ id: String) async throws -> [SegmentEffort] {
        guard UUID(uuidString: id) != nil else { throw APIError.invalidResponse }
        return try await request("api/segments/\(id)/efforts")
    }

    /// Ask the server to check Garmin now instead of waiting for its next scheduled check.
    public func requestGarminSync() async throws {
        var request = URLRequest(url: endpoint.appendingPathComponent("api/garmin/sync"))
        request.httpMethod = "POST"
        request.setValue("local", forHTTPHeaderField: "X-Skrita-Client")
        if !token.isEmpty { request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization") }
        let (_, response) = try await transport.send(request)
        if response.statusCode == 401 || response.statusCode == 403 { throw APIError.unauthorized }
        guard response.statusCode == 202 else { throw APIError.http(response.statusCode) }
    }

    public func upload(_ data: Data, filename: String) async throws {
        guard ["fit", "gpx", "tcx"].contains((filename as NSString).pathExtension.lowercased()) else { throw APIError.unsupportedFormat }
        guard !data.isEmpty && data.count <= 100 * 1024 * 1024 else { throw APIError.tooLarge }
        var parts = URLComponents(url: endpoint.appendingPathComponent("api/imports"), resolvingAgainstBaseURL: false)!
        parts.queryItems = [URLQueryItem(name: "filename", value: filename)]
        var request = URLRequest(url: parts.url!)
        request.httpMethod = "POST"
        request.httpBody = data
        request.setValue("application/octet-stream", forHTTPHeaderField: "Content-Type")
        request.setValue("local", forHTTPHeaderField: "X-Skrita-Client")
        if !token.isEmpty { request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization") }
        let (_, response) = try await transport.send(request)
        if response.statusCode == 401 || response.statusCode == 403 { throw APIError.unauthorized }
        guard response.statusCode == 202 else { throw APIError.http(response.statusCode) }
    }
}
