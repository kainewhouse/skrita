import Foundation

/// A coaching note that an AI model wrote from the server's insights (`coach`).
public struct CoachNote: Decodable, Sendable {
    public struct Day: Decodable, Sendable, Identifiable {
        /// `YYYY-MM-DD`.
        public let date: String
        /// rest, easy, moderate or hard.
        public let effort: String
        public let minutes: Int
        public let session, why: String
        public var id: String { date }
    }
    public let headline, summary, watch: String
    public let days: [Day]
    public let asOf, createdAt, model: String

    /// When the note was written, or nil when the server sent something unreadable.
    public var written: Date? { ISO8601DateFormatter().date(from: createdAt) }
}

public struct CoachState: Decodable, Sendable {
    /// The server is writing a note now.
    public let running: Bool
    /// Why the last attempt failed. The previous note stays available.
    public let error: String?
    public let note: CoachNote?
    /// The models the server tries, in order.
    public let providers: [String]

    /// The same state after the phone lost sight of the server.
    public static func stopped(_ state: CoachState) -> CoachState {
        CoachState(running: false, error: state.error, note: state.note, providers: state.providers)
    }
}

extension APIClient {
    public func coach() async throws -> CoachState { try await get("api/coach") }

    public func askCoach(asOf: String, timezone: String, units: UnitSystem) async throws -> CoachState {
        let (data, response) = try await send("POST", "api/coach", query: [
            URLQueryItem(name: "tz", value: timezone), URLQueryItem(name: "as_of", value: asOf),
            URLQueryItem(name: "units", value: units.rawValue)
        ])
        guard response.statusCode == 202 else { throw APIError.http(response.statusCode) }
        return try APIJSON.decoder().decode(CoachState.self, from: data)
    }
}
