import Foundation

public enum APIError: Error, LocalizedError, Equatable {
    case invalidEndpoint, insecureEndpoint, unauthorized, incompatibleVersion, invalidResponse
    case http(Int), tooLarge, cancelled, unsupportedFormat, noTrack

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
        case .noTrack: return "This activity has no GPS track to export in that format."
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
        if !query.isEmpty {
            parts.queryItems = query
            // URLComponents leaves "+" literal, which servers decode as a space.
            parts.percentEncodedQuery = parts.percentEncodedQuery?.replacingOccurrences(of: "+", with: "%2B")
        }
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

    /// Authenticated raw request for endpoint extensions in other files of this module.
    /// Writes carry the local-client header; 401/403 map to `unauthorized`.
    func send(_ method: String, _ path: String, query: [URLQueryItem] = [], body: Data? = nil,
              contentType: String? = nil, accept: String? = nil) async throws -> (Data, HTTPURLResponse) {
        var parts = URLComponents(url: endpoint.appendingPathComponent(path), resolvingAgainstBaseURL: false)!
        if !query.isEmpty {
            parts.queryItems = query
            parts.percentEncodedQuery = parts.percentEncodedQuery?.replacingOccurrences(of: "+", with: "%2B")
        }
        var request = URLRequest(url: parts.url!)
        request.httpMethod = method
        request.httpBody = body
        if let contentType { request.setValue(contentType, forHTTPHeaderField: "Content-Type") }
        if let accept { request.setValue(accept, forHTTPHeaderField: "Accept") }
        if method != "GET" { request.setValue("local", forHTTPHeaderField: "X-Skrita-Client") }
        if !token.isEmpty { request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization") }
        let (data, response) = try await transport.send(request)
        if response.statusCode == 401 || response.statusCode == 403 { throw APIError.unauthorized }
        return (data, response)
    }

    /// Authenticated JSON GET for endpoint extensions in other files of this module.
    func get<T: Decodable>(_ path: String, query: [URLQueryItem] = []) async throws -> T {
        try await request(path, query: query)
    }

    public func fetchSnapshot() async throws -> LibrarySnapshot {
        let caps: Capabilities = try await request("api/capabilities")
        guard caps.apiVersion == 1 else { throw APIError.incompatibleVersion }
        guard caps.authenticationRequired || isSimulatorLoopback else { throw APIError.insecureEndpoint }
        // Commit a cache snapshot only after all requested resources succeed.
        var activities: [ActivitySummary] = []
        var seen = Set<String>()
        var truncated = false
        if caps.features.contains("activity_search") {
            // Keyset pages cannot skip or repeat rows when activities arrive mid-refresh.
            var cursor: String?
            for page in 0..<25 {
                try Task.checkCancellation()
                let batch = try await searchActivities(ActivitySearchQuery(), cursor: cursor, limit: 200)
                activities.append(contentsOf: batch.items.filter { seen.insert($0.id).inserted })
                cursor = batch.nextCursor
                if cursor == nil { break }
                if page == 24 { truncated = true }
            }
        } else {
            for page in 0..<25 {
                try Task.checkCancellation()
                let batch: [ActivitySummary] = try await request("api/activities", query: [
                    URLQueryItem(name: "limit", value: "200"), URLQueryItem(name: "offset", value: String(page * 200))
                ])
                activities.append(contentsOf: batch.filter { seen.insert($0.id).inserted })
                if batch.count < 200 { break }
                if page == 24 { truncated = true }
            }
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

    /// One keyset page of filtered summaries. Requires capability `activity_search`.
    public func searchActivities(_ query: ActivitySearchQuery, cursor: String? = nil, limit: Int = 50) async throws -> ActivitySearchPage {
        guard (1...200).contains(limit), query.isValid, cursor.map({ $0.hasPrefix("v1.") && $0.count <= 512 }) ?? true else {
            throw APIError.invalidResponse
        }
        var items = query.queryItems()
        items.append(URLQueryItem(name: "limit", value: String(limit)))
        if let cursor { items.append(URLQueryItem(name: "cursor", value: cursor)) }
        return try await request("api/activities/search", query: items)
    }

    public func activityMetadata(_ id: String) async throws -> ActivityMetadata {
        guard UUID(uuidString: id) != nil else { throw APIError.invalidResponse }
        return try await get("api/activities/\(id)/metadata")
    }

    public func setActivityName(_ id: String, name: String?, revision: Int) async throws {
        guard UUID(uuidString: id) != nil else { throw APIError.invalidResponse }
        let body = try JSONSerialization.data(withJSONObject: ["expected_revision": revision, "name": name as Any? ?? NSNull()])
        let (_, response) = try await send("PATCH", "api/activities/\(id)/metadata", body: body, contentType: "application/json")
        guard response.statusCode == 200 else { throw APIError.http(response.statusCode) }
    }

    public func activityDetail(_ id: String) async throws -> ActivityDetail {
        try await request("api/activities/\(id)")
    }

    public func activityCharts(_ id: String, axis: String = "distance", maxPoints: Int = 2000) async throws -> ActivityCharts {
        guard ["distance", "time"].contains(axis), (2...2000).contains(maxPoints) else { throw APIError.invalidResponse }
        return try await request("api/activities/\(id)/charts", query: [URLQueryItem(name: "axis", value: axis), URLQueryItem(name: "max_points", value: String(maxPoints))])
    }

    public func activityPreview(_ id: String, maxPoints: Int = 256) async throws -> ActivityPreview {
        guard (2...512).contains(maxPoints) else { throw APIError.invalidResponse }
        return try await request("api/activities/\(id)/preview", query: [URLQueryItem(name: "max_points", value: String(maxPoints))])
    }

    public func activityLapStats(_ id: String) async throws -> ActivityLapStats {
        try await request("api/activities/\(id)/lap-stats")
    }

    public func activityContext(_ id: String, limit: Int = 50) async throws -> ActivityContext {
        guard (1...200).contains(limit) else { throw APIError.invalidResponse }
        return try await request("api/activities/\(id)/context", query: [URLQueryItem(name: "limit", value: String(limit))])
    }

    public func activityTraining(_ id: String) async throws -> ActivityTraining {
        try await request("api/activities/\(id)/training")
    }

    public func trainingSeries(start: String?, end: String, sport: String? = nil) async throws -> TrainingSeries {
        var query = [URLQueryItem(name: "end", value: end)]
        if let start { query.append(URLQueryItem(name: "start", value: start)) }
        if let sport { query.append(URLQueryItem(name: "sport", value: sport)) }
        return try await request("api/training/series", query: query)
    }

    private struct StreamPage: Decodable {
        struct Sample: Decodable { let latitude: Double?; let longitude: Double? }
        let total: Int
        let samples: [Sample]
    }

    /// The activity's GPS track, evenly thinned to at most `maxPoints` for drawing.
    public func track(_ id: String, maxPoints: Int = 2000) async throws -> [TrackCoordinate] {
        var points: [TrackCoordinate] = []
        var offset = 0
        while offset < 500_000 {
            try Task.checkCancellation()
            let page: StreamPage = try await request("api/activities/\(id)/stream", query: [
                URLQueryItem(name: "offset", value: String(offset)), URLQueryItem(name: "limit", value: "10000")
            ])
            points += page.samples.compactMap { sample in
                guard let lat = sample.latitude, let lon = sample.longitude else { return nil }
                return TrackCoordinate(latitude: lat, longitude: lon)
            }
            offset += page.samples.count
            if page.samples.isEmpty || offset >= page.total { break }
        }
        return Self.thin(points, to: maxPoints)
    }

    /// Keep every n-th item plus the last, so the shape and both ends survive.
    public static func thin<T>(_ items: [T], to limit: Int) -> [T] {
        guard limit > 1, items.count > limit else { return items }
        let step = Double(items.count - 1) / Double(limit - 1)
        return (0..<limit).map { items[Int((Double($0) * step).rounded())] }
    }

    /// Download an activity export (gpx, tcx, kml, geojson, csv or original).
    public func export(_ id: String, format: String) async throws -> ExportedFile {
        guard ["gpx", "tcx", "kml", "geojson", "csv", "original"].contains(format) else { throw APIError.unsupportedFormat }
        var request = URLRequest(url: endpoint.appendingPathComponent("api/activities/\(id)/export/\(format)"))
        if !token.isEmpty { request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization") }
        let (data, response) = try await transport.send(request)
        if response.statusCode == 401 || response.statusCode == 403 { throw APIError.unauthorized }
        if response.statusCode == 409 { throw APIError.noTrack }
        guard response.statusCode == 200 else { throw APIError.http(response.statusCode) }
        guard data.count <= 200 * 1024 * 1024 else { throw APIError.tooLarge }
        let disposition = response.value(forHTTPHeaderField: "Content-Disposition") ?? ""
        return ExportedFile(data: data, filename: Self.filename(fromDisposition: disposition) ?? "activity.\(format)")
    }

    /// The plain `filename="…"` from a Content-Disposition header, reduced to a safe base name.
    public static func filename(fromDisposition header: String) -> String? {
        guard let range = header.range(of: #"filename="([^"]+)""#, options: .regularExpression) else { return nil }
        let quoted = header[range].dropFirst("filename=\"".count).dropLast()
        let name = (String(quoted) as NSString).lastPathComponent
        return name.isEmpty || name.hasPrefix(".") ? nil : name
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
