import Foundation

/// What the owner writes themself: sessions the watch missed, plans and background (`session_log`).
public struct SessionLog: Decodable, Sendable {
    public struct Entry: Decodable, Sendable, Identifiable {
        public let id: String
        /// `YYYY-MM-DD`; a later day than today is a plan.
        public let day: String
        public let text: String
        public let strength: Bool
        public let minutes: Int?
        /// 0 (none) to 10 (worst).
        public let pain: Int?
    }
    public let about: String
    /// Newest first.
    public let entries: [Entry]
}

public struct SessionLogDraft: Encodable, Sendable {
    public static let textLimit = 500
    public static let aboutLimit = 2000
    public var day, text: String
    public var strength: Bool
    public var minutes, pain: Int?

    public init(day: String, text: String, strength: Bool, minutes: Int?, pain: Int?) {
        self.day = day
        self.text = text
        self.strength = strength
        self.minutes = minutes
        self.pain = pain
    }
}

extension APIClient {
    public func sessionLog(today: String) async throws -> SessionLog {
        try await get("api/log", query: [URLQueryItem(name: "today", value: today)])
    }

    public func addToLog(_ draft: SessionLogDraft) async throws {
        try await writeLog("POST", "api/log", body: JSONEncoder().encode(draft), expect: 201)
    }

    public func deleteFromLog(_ id: String) async throws {
        try await writeLog("DELETE", "api/log/\(id)", body: nil, expect: 200)
    }

    public func setAbout(_ text: String) async throws {
        try await writeLog("PUT", "api/log/about", body: JSONEncoder().encode(["text": text]), expect: 200)
    }

    private func writeLog(_ method: String, _ path: String, body: Data?, expect: Int) async throws {
        let (_, response) = try await send(method, path, body: body, contentType: body == nil ? nil : "application/json")
        guard response.statusCode == expect else { throw APIError.http(response.statusCode) }
    }
}
