import Foundation

/// One exact local anniversary from the saved summaries, independent of feed pagination.
public struct OnThisDay: Sendable {
    public let activity: ActivitySummary
    public let years: Int

    public static func pick(from activities: [ActivitySummary], now: Date, zone: TimeZone,
                            lastShown: Date?, dismissed: Date?) -> Self? {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = zone
        let today = calendar.startOfDay(for: now)
        if let dismissed, calendar.isDate(dismissed, inSameDayAs: today) { return nil }
        if let lastShown {
            let days = calendar.dateComponents([.day], from: calendar.startOfDay(for: lastShown), to: today).day ?? 0
            if (1...6).contains(days) { return nil }
        }
        let day = calendar.dateComponents([.year, .month, .day], from: today)
        // Reuse the parsers across the snapshot instead of constructing thousands of formatters.
        let fractional = ISO8601DateFormatter(), regular = ISO8601DateFormatter()
        fractional.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        var matches = [OnThisDay]()
        for activity in activities {
            guard let start = activity.start, let date = regular.date(from: start) ?? fractional.date(from: start) else { continue }
            let then = calendar.dateComponents([.year, .month, .day], from: date)
            guard then.month == day.month, then.day == day.day, let year = day.year,
                  let prior = then.year, prior < year else { continue }
            matches.append(Self(activity: activity, years: year - prior))
        }
        // Keep the same memory through refreshes. Favor a photo, then the most recent year.
        return matches.sorted {
            let left = ($0.activity.photoCount ?? 0) > 0
            let right = ($1.activity.photoCount ?? 0) > 0
            if left != right { return left }
            if $0.years != $1.years { return $0.years < $1.years }
            return $0.activity.id < $1.activity.id
        }.first
    }
}
