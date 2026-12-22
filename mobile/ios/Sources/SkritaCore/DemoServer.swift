import Foundation

/// Answers the app's reads from the bundled fictional library. It never opens a connection.
///
/// `demo-responses.json` maps a request path, plus the query items listed in `choices`, to the
/// response a server gave when `scripts/export_mobile_fixture.py` built the bundle.
struct DemoTransport: HTTPTransport {
    private static let choices = [
        "/api/garmin/trends": ["span"],
        "/api/power/curve": ["start"],
        "/api/training/calendar": ["year"],
        "/api/training/log": ["month", "year"],
        "/api/training/series": ["sport"],
    ]
    private static let answers: [String: Data] = {
        guard let url = Bundle.module.url(forResource: "demo-responses", withExtension: "json"),
              let data = try? Data(contentsOf: url),
              let object = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else { return [:] }
        return object.compactMapValues { try? JSONSerialization.data(withJSONObject: $0) }
    }()

    func send(_ request: URLRequest) async throws -> (Data, HTTPURLResponse) {
        guard let url = request.url, let parts = URLComponents(url: url, resolvingAgainstBaseURL: false) else {
            throw APIError.invalidResponse
        }
        var query: [String: String] = [:]
        for item in parts.queryItems ?? [] { query[item.name] = item.value }
        let chosen = (Self.choices[parts.path] ?? []).compactMap { name in query[name].map { "\(name)=\($0)" } }
        let key = parts.path + (chosen.isEmpty ? "" : "?" + chosen.joined(separator: "&"))
        var body = request.httpMethod ?? "GET" == "GET" ? Self.answers[key] : nil
        if parts.path == "/api/training/series", let whole = body {
            body = try Self.days(of: whole, from: query["start"], through: query["end"])
        }
        guard let response = HTTPURLResponse(url: url, statusCode: body == nil ? 404 : 200, httpVersion: nil, headerFields: nil) else {
            throw APIError.invalidResponse
        }
        return (body ?? Data(), response)
    }

    /// The bundle holds each training series once; a range is a slice of its days.
    private static func days(of series: Data, from start: String?, through end: String?) throws -> Data {
        guard var object = try JSONSerialization.jsonObject(with: series) as? [String: Any],
              let days = object["days"] as? [[String: Any]] else { throw APIError.invalidResponse }
        object["days"] = days.filter { day in
            guard let date = day["date"] as? String else { return false }
            return date >= start ?? "" && date <= end ?? "9999"
        }
        return try JSONSerialization.data(withJSONObject: object)
    }
}

extension APIClient {
    /// A client for the fictional demo library. Only reads that the demo shows are answered.
    public static func demo() throws -> APIClient {
        try APIClient(endpoint: "https://demo.invalid", token: String(repeating: "demo", count: 8), transport: DemoTransport())
    }
}

extension APIJSON {
    /// The day on which the fictional library ends (`YYYY-MM-DD`).
    public static let demoToday = "2026-04-15"
}
