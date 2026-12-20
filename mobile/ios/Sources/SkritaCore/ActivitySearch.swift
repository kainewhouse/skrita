import Foundation

/// Filters for `GET /api/activities/search` (capability `activity_search`).
/// Dates are calendar days (`yyyy-MM-dd`) in `timezone`, both inclusive.
public struct ActivitySearchQuery: Equatable, Hashable, Sendable {
    public static let maxKeywordLength = 200
    public static let maxTerms = 8

    public var keyword: String
    public var sport: String?
    public var startFrom: String?
    public var startTo: String?
    public var timezone: String

    public init(keyword: String = "", sport: String? = nil, startFrom: String? = nil, startTo: String? = nil,
                timezone: String = TimeZone.current.identifier) {
        self.keyword = keyword
        self.sport = sport
        self.startFrom = startFrom
        self.startTo = startTo
        self.timezone = timezone
    }

    public var terms: [String] { keyword.split(whereSeparator: \.isWhitespace).map(String.init) }

    public var isFiltered: Bool { !terms.isEmpty || sport != nil || startFrom != nil || startTo != nil }

    public var isValid: Bool {
        keyword.count <= Self.maxKeywordLength && terms.count <= Self.maxTerms && TimeZone(identifier: timezone) != nil
            && [startFrom, startTo].allSatisfy { $0 == nil || Self.parseDay($0!) != nil }
            && (startFrom == nil || startTo == nil || startFrom! <= startTo!)
    }

    func queryItems() -> [URLQueryItem] {
        var items: [URLQueryItem] = []
        if !terms.isEmpty { items.append(URLQueryItem(name: "q", value: terms.joined(separator: " "))) }
        if let sport { items.append(URLQueryItem(name: "sport", value: sport)) }
        if let startFrom { items.append(URLQueryItem(name: "start_from", value: startFrom)) }
        if let startTo { items.append(URLQueryItem(name: "start_to", value: startTo)) }
        if startFrom != nil || startTo != nil { items.append(URLQueryItem(name: "timezone", value: timezone)) }
        return items
    }

    /// The same filter applied to summaries already on the phone (offline cache, demo,
    /// older servers). Presentation only: it selects rows, it calculates nothing. Case
    /// folding is broader than the server's ASCII-only matching for non-ASCII names.
    public func matches(_ activity: ActivitySummary) -> Bool {
        if let sport, activity.sport != sport && activity.presentationSport != sport { return false }
        for term in terms where activity.presentationName.range(of: term, options: [.caseInsensitive]) == nil { return false }
        if startFrom != nil || startTo != nil {
            guard let date = activity.startDate, let zone = TimeZone(identifier: timezone) else { return false }
            let day = Self.day(date, in: zone)
            if let startFrom, day < startFrom { return false }
            if let startTo, day > startTo { return false }
        }
        return true
    }

    public static func day(_ date: Date, in zone: TimeZone) -> String {
        let formatter = DateFormatter()
        formatter.calendar = Calendar(identifier: .gregorian)
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.timeZone = zone
        formatter.dateFormat = "yyyy-MM-dd"
        return formatter.string(from: date)
    }

    static func parseDay(_ text: String) -> Date? {
        let formatter = DateFormatter()
        formatter.calendar = Calendar(identifier: .gregorian)
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.timeZone = TimeZone(identifier: "UTC")
        formatter.dateFormat = "yyyy-MM-dd"
        guard let date = formatter.date(from: text), formatter.string(from: date) == text else { return nil }
        return date
    }
}

public struct SportCount: Codable, Hashable, Sendable {
    public let sport: String
    public let count: Int
    public init(sport: String, count: Int) { self.sport = sport; self.count = count }
}

/// One keyset page. `total` counts every match; `nextCursor` is nil on the last page.
public struct ActivitySearchPage: Codable, Sendable {
    public let items: [ActivitySummary]
    public let total: Int
    public let nextCursor: String?
    public let limit: Int
    public let order: String
    /// "current_library": PR counts are current records, not achievements at activity time.
    public let prCountBasis: String
    public let sports: [SportCount]

    public init(items: [ActivitySummary], total: Int, nextCursor: String?, limit: Int,
                order: String = "start_desc_id_asc", prCountBasis: String = "current_library", sports: [SportCount]) {
        self.items = items; self.total = total; self.nextCursor = nextCursor; self.limit = limit
        self.order = order; self.prCountBasis = prCountBasis; self.sports = sports
    }
}

/// Pages summaries already held by the phone with the server's order and filters.
/// Cursors are `local:<offset>` and never sent to a server.
public enum LocalActivitySearch {
    public static func page(_ activities: [ActivitySummary], query: ActivitySearchQuery,
                            cursor: String? = nil, limit: Int = 50) -> ActivitySearchPage {
        let offset = cursor.flatMap { $0.hasPrefix("local:") ? Int($0.dropFirst(6)) : nil } ?? 0
        let matches = ordered(activities).filter(query.matches)
        let size = max(1, limit)
        let start = min(max(0, offset), matches.count)
        let end = min(start + size, matches.count)
        var counts: [String: Int] = [:]
        for activity in activities {
            counts[activity.sport, default: 0] += 1
            if let label = activity.displaySport, label != activity.sport { counts[label, default: 0] += 1 }
        }
        let sports = counts.map { SportCount(sport: $0.key, count: $0.value) }
            .sorted { $0.count != $1.count ? $0.count > $1.count : $0.sport < $1.sport }
        return ActivitySearchPage(items: Array(matches[start..<end]), total: matches.count,
                                  nextCursor: end < matches.count ? "local:\(end)" : nil, limit: size, sports: sports)
    }

    /// Newest stored start first, ties by ID, unknown starts last (the server's order).
    public static func ordered(_ activities: [ActivitySummary]) -> [ActivitySummary] {
        activities.sorted { a, b in
            switch (a.start, b.start) {
            case let (x?, y?) where x != y: return x > y
            case (nil, _?): return false
            case (_?, nil): return true
            default: return a.id < b.id
            }
        }
    }
}
