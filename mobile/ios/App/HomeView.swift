import SwiftUI
import Charts
import SkritaCore

/// Home: weekly/monthly totals, streak, training log, fitness, weekly load, zones and best efforts.
/// Everything is computed by the server (`home_cards`); this view only presents it.
struct HomeView: View {
    @EnvironmentObject var model: LibraryModel
    @State private var sport: String?
    @State private var cards: HomeCards?
    @State private var error: String?
    @State private var loading = false
    @AppStorage("homeWeekMetric") private var weekMetric = HomeMetric.distance.rawValue

    private var reloadKey: String {
        "\(model.nameEditEpoch)|\(model.endpoint)|\(model.isDemo)|\(sport ?? "all")|\(model.snapshot?.savedAt.timeIntervalSince1970 ?? 0)"
    }

    var body: some View {
        List {
            Section { ConnectionBanner() }.listSectionSpacing(10)
            if !model.supportsHome {
                Section {
                    ContentUnavailableView("Home needs a newer server", systemImage: "square.grid.2x2",
                        description: Text("Update the Skrita server to see weekly totals, streaks and training cards. Activities, records and training still work."))
                }
            } else {
                if model.isDemo {
                    Section {
                        Text("Fictional multi-sport sample dated \(cards?.asOf ?? "April 2026"), separate from the three demo rides.")
                            .font(.caption).foregroundStyle(.secondary)
                    }
                }
                if let error {
                    Section {
                        Text(error).font(.caption).foregroundStyle(.orange)
                        Button("Retry Home") { Task { await load() } }
                    }
                }
                if let cards {
                    sportFilter(cards)
                    thisWeek(cards)
                    if model.supportsDiscovery {
                        Section {
                            NavigationLink { DiscoveryView() } label: {
                                Label("Explore routes and segments", systemImage: "map.fill").font(.headline)
                            }.accessibilityIdentifier("exploreRoutes")
                        }.listSectionSpacing(14)
                    }
                    if model.supportsGarminInsights {
                        Section {
                            NavigationLink { GarminTrendsView() } label: {
                                HStack(spacing: 12) {
                                    Image(systemName: "waveform.path.ecg").font(.title2).foregroundStyle(Color.trailAccent)
                                    VStack(alignment: .leading, spacing: 4) {
                                        Text("Garmin trends").font(.headline)
                                        Text("Sleep, heart rate, steps and more").font(.caption).foregroundStyle(.secondary)
                                    }
                                }.padding(.vertical, 3)
                            }.accessibilityIdentifier("homeGarminTrends")
                        }
                    }
                    streak(cards)
                    trainingLog(cards)
                    fitness(cards)
                    weeklyLoad(cards)
                    zones(cards)
                    bestEfforts(cards)
                    monthly(cards)
                    if cards.pendingAnalysisCount > 0 || cards.undatedCount > 0 {
                        Section {
                            Text("\(cards.pendingAnalysisCount) activities await analysis and \(cards.undatedCount) have no date; their values are not included yet.")
                                .font(.caption).foregroundStyle(.secondary)
                        }
                    }
                } else if loading {
                    Section { ProgressView("Loading Home") }
                }
            }
            Section("Library") {
                NavigationLink { RecordsView() } label: { Label("All records", systemImage: "medal") }
                    .accessibilityIdentifier("homeRecordsLink")
                NavigationLink { SegmentsView() } label: { Label("Segments", systemImage: "point.topleft.down.to.point.bottomright.curvepath") }
                    .accessibilityIdentifier("homeSegmentsLink")
            }
        }
        .navigationTitle("Home")
        .refreshable { await model.refresh(); await load() }
        .task(id: reloadKey) { await load() }
    }

    private func load() async {
        guard model.supportsHome else { cards = nil; return }
        loading = true
        defer { loading = false }
        do {
            let loaded = try await model.homeCards(sport: sport)
            try Task.checkCancellation()
            cards = loaded
            error = nil
        } catch {
            if Task.isCancelled { return }
            if case APIError.cancelled = error { return }
            self.error = cards == nil ? model.describe(error) : "Showing earlier Home values. \(model.describe(error))"
        }
    }

    // MARK: Cards

    @ViewBuilder private func sportFilter(_ cards: HomeCards) -> some View {
        if cards.sports.count > 1 || sport != nil {
            Section {
                ScrollView(.horizontal, showsIndicators: false) {
                    HStack {
                        chip("All", selected: sport == nil) { sport = nil }
                        ForEach(cards.sports) { item in
                            chip(sportName(item.sport), selected: sport == item.sport) { sport = item.sport }
                        }
                    }
                }
                .accessibilityIdentifier("homeSportFilter")
                .listRowInsets(EdgeInsets(top: 4, leading: 0, bottom: 4, trailing: 0))
                .listRowBackground(Color.clear)
            }.listSectionSpacing(10)
        }
    }

    private func chip(_ title: String, selected: Bool, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Text(title).font(.subheadline.weight(.semibold))
                .foregroundStyle(selected ? Color.white : Color.primary)
                .padding(.horizontal, 15).padding(.vertical, 9)
                .background(selected ? Color.trailPine : Color(uiColor: .secondarySystemGroupedBackground), in: Capsule())
        }.buttonStyle(.plain)
            .accessibilityAddTraits(selected ? .isSelected : [])
    }

    private func thisWeek(_ cards: HomeCards) -> some View {
        let metric = HomeMetric(rawValue: weekMetric) ?? .distance
        let totals = cards.thisWeek.totals
        return Section {
            NavigationLink {
                ProgressDetailView(sport: sport, initialMetric: metric)
            } label: {
                VStack(alignment: .leading, spacing: 14) {
                    HStack {
                        Text("This week").font(.headline)
                        Spacer()
                        Text(dayRange(cards.thisWeek.start, cards.thisWeek.end)).font(.caption.weight(.medium))
                        Image(systemName: "arrow.up.right").font(.caption.bold())
                    }
                    VStack(alignment: .leading, spacing: 1) {
                        Text(metric.title).font(.subheadline.weight(.medium))
                        Text(homeValue(metric, metric.value(totals)))
                            .font(.system(.largeTitle, design: .rounded, weight: .bold))
                            .foregroundStyle(Color.trailMint).monospacedDigit()
                    }
                    HStack {
                        ForEach(HomeMetric.allCases.filter { $0 != metric }) { item in
                            VStack(alignment: .leading, spacing: 3) {
                                Text(item.title).font(.caption).foregroundStyle(.white.opacity(0.8))
                                Text(homeValue(item, item.value(totals)))
                                    .font(.system(.headline, design: .rounded, weight: .semibold))
                                    .lineLimit(1).minimumScaleFactor(0.65)
                            }.frame(maxWidth: .infinity, alignment: .leading)
                        }
                    }
                    if cards.thisWeek.weeks.allSatisfy({ $0.count == 0 }) {
                        Text("No activities in the last 12 weeks.").font(.subheadline)
                    } else {
                        Chart(Array(cards.thisWeek.weeks.enumerated()), id: \.offset) { index, week in
                            BarMark(x: .value("Week", index), y: .value(metric.title, plotValue(metric, metric.value(week))), width: .fixed(12))
                                .foregroundStyle(index == cards.thisWeek.weeks.count - 1 ? Color.trailMint : Color.trailMint.opacity(0.48))
                                .cornerRadius(3)
                        }
                        .chartXAxis { weekAxis(cards.thisWeek.weeks.map(\.start)) }.chartXScale(domain: indexDomain(cards.thisWeek.weeks.count))
                        .chartYAxis { AxisMarks(values: .automatic(desiredCount: 3)) { value in
                            AxisGridLine(); AxisValueLabel { Text(axisValue(metric, value.as(Double.self))) } } }
                        .frame(height: 110).environment(\.colorScheme, .dark)
                        .accessibilityLabel("\(metric.title) for the last 12 weeks")
                    }
                    missingNote(totals, metric: nil)
                }.foregroundStyle(.white).padding(.vertical, 9)
            }
            .navigationLinkIndicatorVisibility(.hidden)
            .listRowBackground(ContourBackground())
            .accessibilityIdentifier("homeThisWeekCard")
            Picker("Chart", selection: $weekMetric) {
                ForEach(HomeMetric.allCases) { Text($0.title).tag($0.rawValue) }
            }.pickerStyle(.segmented).accessibilityIdentifier("homeWeekMetric")
        }.listSectionSpacing(16)
    }

    private func streak(_ cards: HomeCards) -> some View {
        Section("Streak") {
            NavigationLink { StreakDetailView(streak: cards.streak) } label: {
                HStack {
                    stat("Current", weeks(cards.streak.currentWeeks))
                    stat("Longest", weeks(cards.streak.longestWeeks))
                    stat("Active weeks", String(cards.streak.activeWeeks))
                }
            }
            if cards.streak.currentWeeks > 0 && !cards.streak.currentIncludesThisWeek {
                Text("Record an activity this week to continue the streak.").font(.caption).foregroundStyle(.secondary)
            }
        }
    }

    private func trainingLog(_ cards: HomeCards) -> some View {
        let all = (cards.trainingLog.thisWeek.days + cards.trainingLog.lastWeek.days).flatMap(\.activities)
        let longest = all.compactMap(\.durationS).max() ?? 1
        let sports = Array(Set(all.map(\.sport))).sorted()
        return Section("Training log") {
            NavigationLink { TrainingLogDetailView(log: cards.trainingLog) } label: {
                VStack(alignment: .leading, spacing: 6) {
                    HStack(spacing: 0) {
                        Text("").frame(width: 70, alignment: .leading)
                        ForEach(["M", "T", "W", "T", "F", "S", "S"].indices, id: \.self) { index in
                            Text(["M", "T", "W", "T", "F", "S", "S"][index]).font(.caption2).foregroundStyle(.secondary).frame(maxWidth: .infinity)
                        }
                    }
                    logRow("This week", cards.trainingLog.thisWeek, longest: longest)
                    logRow("Last week", cards.trainingLog.lastWeek, longest: longest)
                    if !sports.isEmpty {
                        LazyVGrid(columns: [GridItem(.adaptive(minimum: 120), alignment: .leading)], alignment: .leading, spacing: 4) {
                            ForEach(sports, id: \.self) { item in
                                HStack(spacing: 4) { Circle().fill(sportColor(item)).frame(width: 8, height: 8); Text(sportName(item)).font(.caption2).lineLimit(1).minimumScaleFactor(0.8) }
                            }
                        }.foregroundStyle(.secondary)
                    }
                }
            }
        }
    }

    private func logRow(_ title: String, _ week: HomeCards.LogWeek, longest: Double) -> some View {
        HStack(spacing: 0) {
            Text(title).font(.caption).frame(width: 70, alignment: .leading)
            ForEach(week.days) { day in
                ZStack {
                    if day.activities.isEmpty {
                        Circle().fill(Color.secondary.opacity(0.25)).frame(width: 4, height: 4)
                    }
                    ForEach(day.activities.reversed()) { activity in
                        let size = 8 + 18 * sqrt(max(0, activity.durationS ?? 0) / longest)
                        Circle().fill(sportColor(activity.sport)).frame(width: size, height: size)
                            .overlay(Circle().stroke(Color(uiColor: .systemBackground), lineWidth: 1))
                    }
                }
                .frame(maxWidth: .infinity, minHeight: 28)
                .accessibilityElement(children: .ignore)
                .accessibilityLabel(day.activities.isEmpty ? "\(day.date): rest" :
                    "\(day.date): " + day.activities.map { "\(sportName($0.sport)) \(duration($0.durationS))" }.joined(separator: ", "))
            }
        }
    }

    private func fitness(_ cards: HomeCards) -> some View {
        let fitness = cards.fitness
        return Section("Fitness") {
            NavigationLink { FitnessDetailView(fitness: fitness, sport: sport) } label: {
                VStack(alignment: .leading, spacing: 8) {
                    HStack {
                        stat("Fitness", number(fitness.current, suffix: ""))
                        stat("30-day change", signed(fitness.change30Days))
                        stat("Form", number(fitness.form, suffix: ""))
                    }
                    Chart(fitness.days.filter { $0.fitness != nil }) { day in
                        LineMark(x: .value("Day", APIJSON.day(day.date) ?? .distantPast), y: .value("Fitness", day.fitness ?? 0))
                            .foregroundStyle(.green).lineStyle(StrokeStyle(lineWidth: 2))
                    }
                    .chartXAxis(.hidden).chartYAxis(.hidden).frame(height: 60)
                    .accessibilityLabel("Fitness trend for 90 days")
                    fitnessNotes(fitness)
                }
            }
        }
    }

    private func weeklyLoad(_ cards: HomeCards) -> some View {
        let load = cards.weeklyLoad
        return Section {
            NavigationLink { WeeklyLoadDetailView(load: load, sport: sport) } label: {
                VStack(alignment: .leading, spacing: 8) {
                    HStack {
                        stat("This week", number(load.thisWeek.total, suffix: ""))
                        stat("Usual range", load.band.map { "\(Int($0.low.rounded()))–\(Int($0.high.rounded()))" } ?? "Not enough history")
                        stat("Last week", number(load.lastWeek.total, suffix: ""))
                    }
                    Chart {
                        if let band = load.band {
                            RectangleMark(xStart: .value("Start", 0), xEnd: .value("End", 6), yStart: .value("Low", band.low), yEnd: .value("High", band.high))
                                .foregroundStyle(Color.green.opacity(0.15))
                        }
                        ForEach(Array(load.lastWeekCumulative.enumerated()), id: \.offset) { index, value in
                            if let value {
                                LineMark(x: .value("Day", index), y: .value("Load", value), series: .value("Week", "Last week"))
                                    .foregroundStyle(.secondary).lineStyle(StrokeStyle(lineWidth: 2, dash: [4, 3]))
                            }
                        }
                        ForEach(Array(load.thisWeekCumulative.enumerated()), id: \.offset) { index, value in
                            if let value {
                                LineMark(x: .value("Day", index), y: .value("Load", value), series: .value("Week", "This week"))
                                    .foregroundStyle(.green).lineStyle(StrokeStyle(lineWidth: 2))
                            }
                        }
                    }
                    .chartXScale(domain: -0.3...6.3)
                    .chartXAxis { AxisMarks(values: Array(0...6)) { value in
                        AxisValueLabel { Text(["M", "T", "W", "T", "F", "S", "S"][value.as(Int.self) ?? 0]) } } }
                    .frame(height: 100)
                    .accessibilityLabel("Cumulative load this week compared with last week")
                    Text(loadStatus(load)).font(.caption)
                }
            }
        } header: { Text("Weekly load") } footer: {
            Text("\(load.label): heart-rate-reserve zone minutes × weights. Not Strava Relative Effort.")
        }
    }

    private func zones(_ cards: HomeCards) -> some View {
        let zones = cards.zones
        let total = zones.zoneSeconds.reduce(0, +)
        return Section("Heart-rate zones · last \(zones.days) days") {
            NavigationLink { ZonesDetailView(zones: zones) } label: {
                VStack(alignment: .leading, spacing: 8) {
                    if let top = zones.topZone {
                        Text("Most time in zone \(top): \(duration(zones.zoneSeconds[top - 1])) (\(signedDuration(zones.topZoneChangeS)) vs prior \(zones.days) days)")
                            .font(.subheadline)
                    } else {
                        Text("No heart-rate zone time in this period.").font(.subheadline)
                    }
                    if total > 0 {
                        GeometryReader { proxy in
                            HStack(spacing: 2) {
                                ForEach(0..<5, id: \.self) { index in
                                    Rectangle().fill(zoneColor(index))
                                        .frame(width: max(0, (proxy.size.width - 8) * zones.zoneSeconds[index] / total))
                                }
                            }
                        }
                        .frame(height: 12).clipShape(RoundedRectangle(cornerRadius: 4))
                        .accessibilityLabel((0..<5).map { "Zone \($0 + 1) \(duration(zones.zoneSeconds[$0]))" }.joined(separator: ", "))
                    }
                    if zones.excludedCount > 0 {
                        Text("\(zones.excludedCount) activities have no heart-rate zone result yet.").font(.caption).foregroundStyle(.secondary)
                    }
                }
            }
        }
    }

    private func bestEfforts(_ cards: HomeCards) -> some View {
        Section {
            if cards.bestEfforts.items.isEmpty {
                Text("No eligible best efforts yet.").font(.caption)
            }
            ForEach(cards.bestEfforts.items) { effort in
                if let activity = model.activity(id: effort.activityId) {
                    NavigationLink { ActivityView(activity: activity) } label: { effortRow(effort) }
                } else {
                    effortRow(effort)
                }
            }
        } header: { Text("Recent best efforts") } footer: {
            Text("Current-library ranks: each is the best in your library today, shown by the date it was set.")
        }
    }

    private func effortRow(_ effort: HomeCards.Effort) -> some View {
        HStack(alignment: .top) {
            Image(systemName: "medal.fill").foregroundStyle(.yellow)
            VStack(alignment: .leading, spacing: 3) {
                LabeledContent(effort.kind == "power" ? "\(duration(effort.target)) power" : UnitSystem.saved().targetText(effort.target),
                               value: effort.kind == "power" ? number(effort.value, suffix: "W") : duration(effort.value))
                    .font(.subheadline)
                Text("\(shortDate(effort.date)) · \(model.activityLabel(id: effort.activityId, fallback: effort.activityName, sport: effort.sport))").font(.caption).foregroundStyle(.secondary)
            }
        }
    }

    private func monthly(_ cards: HomeCards) -> some View {
        let monthly = cards.monthly
        return Section("This month") {
            NavigationLink { MonthlyDetailView(monthly: monthly, sport: sport) } label: {
                VStack(alignment: .leading, spacing: 8) {
                    HStack {
                        stat("This month", homeValue(.time, monthly.thisMonthTotals.movingTimeS))
                        stat("Last month to \(shortDate(monthly.sameDay))", homeValue(.time, monthly.lastMonthSameDayTotals.movingTimeS))
                    }
                    MonthlyChart(monthly: monthly, metric: .time).frame(height: 100)
                }
            }
        }
    }

    private func loadStatus(_ load: HomeCards.WeeklyLoad) -> String {
        var text: String
        switch load.status {
        case "below": text = "Below your usual weekly range so far."
        case "within": text = "Within your usual weekly range."
        case "above": text = "Above your usual weekly range."
        default: text = load.bandReason == "no_scored_activities" ? "No scored heart-rate activities in recent weeks." : "Needs four recent weeks of history for a usual range."
        }
        let unscored = load.thisWeek.unscored + load.thisWeek.pending
        if unscored > 0 { text += " \(unscored) activities this week have no load yet." }
        return text
    }
}

// MARK: Shared formatting

extension HomeMetric {
    var title: String {
        switch self {
        case .distance: return "Distance"
        case .elevation: return "Elevation"
        case .time: return "Time"
        case .count: return "Activities"
        }
    }
}

func homeValue(_ metric: HomeMetric, _ value: Double?) -> String {
    guard let value else { return "Unknown" }
    switch metric {
    case .distance: return UnitSystem.saved().distanceText(value, digits: 1)
    case .elevation: return UnitSystem.saved().elevationText(value)
    case .time:
        let minutes = Int((value / 60).rounded())
        return "\(minutes / 60)h \(minutes % 60)m"
    case .count: return String(Int(value))
    }
}

/// Distance and elevation are plotted in display units so axis ticks stay round.
func plotValue(_ metric: HomeMetric, _ value: Double) -> Double {
    switch metric {
    case .distance: return UnitSystem.saved().distance(value)
    case .elevation: return UnitSystem.saved().elevation(value)
    case .time, .count: return value
    }
}

func axisValue(_ metric: HomeMetric, _ value: Double?) -> String {
    guard let value else { return "" }
    switch metric {
    case .time: return String(format: "%.0fh", value / 3600)
    default: return String(format: "%.0f", value)
    }
}

func signed(_ value: Double?) -> String {
    guard let value else { return "Unknown" }
    return String(format: "%+.0f", value)
}

func signedDuration(_ value: Double?) -> String {
    guard let value else { return "no change" }
    return (value < 0 ? "−" : "+") + duration(abs(value))
}

func weeks(_ count: Int) -> String { count == 1 ? "1 week" : "\(count) weeks" }

func shortDate(_ day: String) -> String {
    guard let date = APIJSON.day(day) else { return day }
    return date.formatted(.dateTime.month(.abbreviated).day())
}

func dayRange(_ start: String, _ end: String) -> String { "\(shortDate(start)) – \(shortDate(end))" }

/// Fixed sport → hue assignment (identity follows the sport, never its rank or the filter).
func sportColor(_ sport: String) -> Color {
    let palette: [String: UInt32] = [
        "running": 0x338ced, "trail_running": 0x338ced, "indoor_running": 0x338ced,
        "cycling": 0xe76624, "indoor_cycling": 0xe76624, "e_cycling": 0xe76624,
        "hiking": 0x00a888, "walking": 0x00a888, "snowshoeing": 0x00a888,
        "cross_country_skiing": 0xd28e05, "backcountry_skiing": 0x337fc4, "alpine_skiing": 0x9887ef, "snowboarding": 0x9887ef,
        "swimming": 0xe24d8b, "rowing": 0xeb6263, "indoor_rowing": 0xeb6263,
    ]
    let family = ["mountain_biking":"cycling", "gravel_cycling":"cycling", "road_biking":"cycling",
                  "resort_skiing":"alpine_skiing", "skate_skiing":"cross_country_skiing",
                  "lap_swimming":"swimming", "open_water_swimming":"swimming"]
    guard let hex = palette[family[sport] ?? sport] else { return .gray }
    return Color(red: Double((hex >> 16) & 0xff) / 255, green: Double((hex >> 8) & 0xff) / 255, blue: Double(hex & 0xff) / 255)
}

/// One hue, light → dark, for ordered zones 1–5.
func zoneColor(_ index: Int) -> Color { Color.green.opacity(0.3 + 0.175 * Double(index)) }

@ViewBuilder func stat(_ title: String, _ value: String) -> some View {
    VStack(alignment: .leading, spacing: 2) {
        Text(title).font(.caption).foregroundStyle(.secondary).lineLimit(1).minimumScaleFactor(0.8)
        Text(value).font(.headline).monospacedDigit().lineLimit(1).minimumScaleFactor(0.7)
    }.frame(maxWidth: .infinity, alignment: .leading)
}

@ViewBuilder func missingNote(_ totals: HomeTotals, metric: HomeMetric?) -> some View {
    let counts = metric.map { [$0.missing(totals)] } ?? [totals.missing.distanceM, totals.missing.elevationGainM, totals.missing.movingTimeS]
    if let most = counts.max(), most > 0 {
        Text("\(most) of \(totals.count) activities lack some values; totals include known values only.")
            .font(.caption).foregroundStyle(.secondary)
    }
}

@ViewBuilder func fitnessNotes(_ fitness: HomeCards.Fitness) -> some View {
    if fitness.flags.contains("warm_up") {
        Text("Still warming up from the start of your imported history.").font(.caption).foregroundStyle(.secondary)
    }
    if fitness.flags.contains("history_incomplete") {
        Text("Some activities have no usable heart-rate load; values carry forward across them.").font(.caption).foregroundStyle(.secondary)
    }
}

/// Half a slot of padding on both sides so the first and last bars clear the axis labels.
func indexDomain(_ count: Int) -> ClosedRange<Double> { -0.6...(Double(max(count, 1)) - 0.4) }

func chartDate(_ date: String, dates: [String]) -> String {
    guard let first = dates.first, let last = dates.last, first.prefix(4) != last.prefix(4),
          let value = APIJSON.day(date) else { return shortDate(date) }
    return value.formatted(.dateTime.month(.abbreviated).year(.twoDigits))
}

func weekAxis(_ starts: [String]) -> some AxisContent {
    AxisMarks(values: Array(Swift.stride(from: 0, to: starts.count, by: max(1, starts.count / 4)))) { value in
        AxisValueLabel { Text(value.as(Int.self).flatMap { starts.indices.contains($0) ? chartDate(starts[$0], dates: starts) : nil } ?? "") }
    }
}

// MARK: Drill-downs

struct ProgressDetailView: View {
    @EnvironmentObject var model: LibraryModel
    let sport: String?
    @State var metric: HomeMetric
    @State private var window = HistoryWindow(span: "1mo")
    private var range: String { window.progressRange }
    @State private var progress: HomeProgress?
    @State private var error: String?

    let cumulative: Bool
    init(sport: String?, initialMetric: HomeMetric, cumulative: Bool = false) {
        self.cumulative = cumulative
        self.sport = sport
        _metric = State(initialValue: initialMetric)
    }

    var body: some View {
        List {
            Section {
                Picker("Metric", selection: $metric) {
                    ForEach(HomeMetric.allCases) { Text($0.title).tag($0) }
                }.pickerStyle(.segmented).accessibilityIdentifier("progressMetric")
                HistoryWindowControl(window: $window, identifier: "progressRange", extra: true)
            }
            if let error { Section { Text(error).font(.caption).foregroundStyle(.orange) } }
            if let progress {
                Section {
                    VStack(alignment: .leading, spacing: 4) {
                        Text(homeValue(metric, metric.value(progress.totals))).font(.largeTitle.bold()).monospacedDigit()
                            .accessibilityIdentifier("progressTotal")
                        if progress.range != "ALL" { Text(changeText(progress)).font(.subheadline).foregroundStyle(.secondary) }
                        Text("\(progress.start) – \(progress.end) · totals by \(progress.bucket)")
                            .font(.caption).foregroundStyle(.secondary)
                    }
                    let running = progress.buckets.reduce(into: [Double]()) { values, row in
                        values.append((values.last ?? 0) + metric.value(row))
                    }
                    Chart(Array(progress.buckets.enumerated()), id: \.offset) { index, bucket in
                        if cumulative {
                            LineMark(x: .value("Period", index), y: .value(metric.title, plotValue(metric, running[index])))
                                .foregroundStyle(Color.trailAccent).symbol(.circle).symbolSize(10)
                        } else {
                        BarMark(x: .value("Period", index), y: .value(metric.title, plotValue(metric, metric.value(bucket))), width: .fixed(CGFloat(max(2, 220 / max(1, progress.buckets.count)))))
                            .foregroundStyle(.green).cornerRadius(2)
                        }
                    }
                    .chartXAxis { weekAxis(progress.buckets.map(\.start)) }.chartXScale(domain: indexDomain(progress.buckets.count))
                    .chartYAxis { AxisMarks(values: .automatic(desiredCount: 4)) { value in
                        AxisGridLine(); AxisValueLabel { Text(axisValue(metric, value.as(Double.self))) } } }
                    .frame(height: 220)
                    missingNote(progress.totals, metric: metric)
                }
                if progress.range != "ALL" {
                Section {
                    LabeledContent("Prior range", value: dayRange(progress.priorStart, progress.priorEnd))
                    LabeledContent("Prior total", value: homeValue(metric, metric.value(progress.priorTotals)))
                } footer: {
                    Text(progress.range == "YTD" ? "Year to date compares with the same dates last year." : "Compared with the same number of days immediately before.")
                }
                }
            } else if error == nil {
                Section { ProgressView() }
            }
        }
        .navigationTitle(cumulative ? "Cumulative progress" : "Progress")
        .task(id: window.key) { await load() }
    }

    private func changeText(_ progress: HomeProgress) -> String {
        guard let change = progress.changePct.value(metric) else {
            return metric.value(progress.priorTotals) == 0 ? "No activity in the prior range" : "No change data"
        }
        return String(format: "%+.0f%% vs prior %@", change, progress.range)
    }

    private func load() async {
        do {
            progress = nil
            let result = try await model.homeProgress(range: range, sport: sport, asOf: window.endKey)
            guard !Task.isCancelled else { return }
            progress = result
            error = nil
        } catch {
            if !Task.isCancelled { self.error = model.describe(error) }
        }
    }
}

struct StreakDetailView: View {
    let streak: HomeCards.Streak
    var body: some View {
        List {
            Section {
                LabeledContent("Current streak", value: weeks(streak.currentWeeks))
                if let start = streak.currentStart { LabeledContent("Since", value: shortDate(start)) }
                LabeledContent("Longest streak", value: weeks(streak.longestWeeks))
                if let start = streak.longestStart, let end = streak.longestEnd { LabeledContent("Longest", value: dayRange(start, end)) }
            } footer: {
                Text("A week (Monday–Sunday, your time zone) counts when it has at least one activity. The current week cannot break a streak until it ends.")
            }
            Section("Recent streaks") {
                ForEach(streak.runs) { run in
                    LabeledContent(dayRange(run.start, run.end), value: weeks(run.weeks))
                }
            }
        }.navigationTitle("Streak")
    }
}

struct TrainingLogDetailView: View {
    @EnvironmentObject var model: LibraryModel
    let log: HomeCards.TrainingLog
    var body: some View {
        List {
            week("This week", log.thisWeek)
            week("Last week", log.lastWeek)
        }.navigationTitle("Training log")
    }

    @ViewBuilder private func week(_ title: String, _ week: HomeCards.LogWeek) -> some View {
        Section("\(title) · \(dayRange(week.start, week.end))") {
            ForEach(week.days.filter { !$0.activities.isEmpty }) { day in
                ForEach(day.activities) { activity in
                    let row = HStack {
                        Circle().fill(sportColor(activity.sport)).frame(width: 10, height: 10)
                        VStack(alignment: .leading) {
                            Text(model.displayName(id: activity.id, fallback: activity.name))
                            Text("\(shortDate(day.date)) · \(sportName(model.activity(id: activity.id)?.presentationSport ?? activity.sport)) · \(duration(activity.durationS))\(activity.durationBasis == "elapsed" ? " elapsed" : "")")
                                .font(.caption).foregroundStyle(.secondary)
                        }
                    }
                    if let summary = model.activity(id: activity.id) {
                        NavigationLink { ActivityView(activity: summary) } label: { row }
                    } else { row }
                }
            }
            if week.days.allSatisfy({ $0.activities.isEmpty }) { Text("No activities").foregroundStyle(.secondary) }
            if week.truncated > 0 { Text("\(week.truncated) more activities not shown").font(.caption) }
        }
    }
}

struct FitnessDetailView: View {
    @EnvironmentObject var model: LibraryModel
    let fitness: HomeCards.Fitness
    let sport: String?
    var body: some View {
        List {
            if model.isDemo {
            Section {
                TrainingTrendChart(days: fitness.days.map { .init($0.date, fitness: $0.fitness, fatigue: $0.fatigue, form: $0.form, load: $0.load) }, showsForm: true)
                    .accessibilityIdentifier("fitnessChart")
                Text("Form (yesterday's fitness minus fatigue)").font(.caption).foregroundStyle(.secondary)
            }
            Section {
                LabeledContent("Fitness", value: number(fitness.current, suffix: ""))
                LabeledContent("Fatigue", value: number(fitness.fatigue, suffix: ""))
                LabeledContent("Form", value: number(fitness.form, suffix: ""))
                LabeledContent("Change over 30 days", value: signed(fitness.change30Days))
                fitnessNotes(fitness)
            } footer: {
                Text("Heart-rate zone load with \(Int(fitness.fitnessDays))-day and \(Int(fitness.fatigueDays))-day averages, days in \(fitness.timezone). Describes training trends, not medical readiness.")
            }
            } else { TrainingHistory(sport: sport, mode: .fitness) }
        }.navigationTitle("Fitness")
    }
}

struct WeeklyLoadDetailView: View {
    @EnvironmentObject var model: LibraryModel
    let load: HomeCards.WeeklyLoad
    let sport: String?
    var body: some View {
        List {
            if model.isDemo {
            Section {
                Chart {
                    if let band = load.band {
                        RectangleMark(yStart: .value("Low", band.low), yEnd: .value("High", band.high))
                            .foregroundStyle(Color.green.opacity(0.15))
                    }
                    ForEach(Array(load.weeks.enumerated()), id: \.offset) { index, week in
                        BarMark(x: .value("Week", index), y: .value("Load", week.total), width: .fixed(12))
                            .foregroundStyle(week.pending + week.unscored > 0 ? Color.green.opacity(0.5) : Color.green)
                            .cornerRadius(3)
                    }
                }
                .chartXAxis { weekAxis(load.weeks.map(\.start)) }.chartXScale(domain: indexDomain(load.weeks.count))
                .frame(height: 220).accessibilityIdentifier("weeklyLoadChart")
                if let band = load.band {
                    Text("Usual range \(Int(band.low.rounded()))–\(Int(band.high.rounded())): middle half (25th–75th percentile) of \(band.weeksUsed) recent complete weeks.")
                        .font(.caption)
                } else {
                    Text("A usual range needs at least four recent complete weeks.").font(.caption)
                }
            } footer: { Text("\(load.label). Paler bars include activities without a load. Not Strava Relative Effort.") }
            } else {
                TrainingHistory(sport: sport, mode: .load)
                if let band = load.band {
                    Text("Recent weekly range \(Int(band.low.rounded()))–\(Int(band.high.rounded())) · middle half of \(band.weeksUsed) recent complete weeks.").font(.caption)
                }
            }
            Section("This week") {
                ForEach(load.activities) { activity in
                    let row = LabeledContent(model.displayName(id: activity.id, fallback: activity.name), value: activity.load.map { String(format: "%.0f", $0) } ?? (activity.state == "pending" ? "Pending" : "No load"))
                    if let summary = model.activity(id: activity.id) {
                        NavigationLink { ActivityView(activity: summary) } label: { row }
                    } else { row }
                }
                if load.activities.isEmpty { Text("No activities yet this week").foregroundStyle(.secondary) }
            }
        }.navigationTitle("Weekly load")
    }
}

struct ZonesDetailView: View {
    let zones: HomeCards.Zones
    var body: some View {
        List {
            Section {
                ForEach(0..<5, id: \.self) { index in
                    LabeledContent("Zone \(index + 1)") {
                        Text("\(duration(zones.zoneSeconds[index])) · prior \(duration(zones.priorZoneSeconds[index]))").monospacedDigit()
                    }
                }
                LabeledContent("Below zone 1") { Text("\(duration(zones.belowZoneSeconds)) · prior \(duration(zones.priorBelowZoneSeconds))").monospacedDigit() }
            } header: { Text("\(dayRange(zones.start, zones.end))") } footer: {
                Text("Heart-rate-reserve zones from \(zones.activityCount) activities with a heart-rate profile. Prior is the \(zones.days) days before.")
            }
        }.navigationTitle("Heart-rate zones")
    }
}

struct MonthlyChart: View {
    let monthly: HomeCards.Monthly
    let metric: HomeMetric
    var body: some View {
        Chart {
            ForEach(Array(monthly.lastMonth.days.enumerated()), id: \.offset) { index, day in
                LineMark(x: .value("Day of month", index + 1), y: .value(metric.title, plotValue(metric, day.value(metric))), series: .value("Month", "Last month"))
                    .foregroundStyle(by: .value("Month", "Last month")).lineStyle(StrokeStyle(lineWidth: 2, dash: [4, 3]))
            }
            ForEach(Array(monthly.thisMonth.days.enumerated()), id: \.offset) { index, day in
                LineMark(x: .value("Day of month", index + 1), y: .value(metric.title, plotValue(metric, day.value(metric))), series: .value("Month", "This month"))
                    .foregroundStyle(by: .value("Month", "This month")).lineStyle(StrokeStyle(lineWidth: 2))
            }
        }
        .chartForegroundStyleScale(["This month": Color.green, "Last month": Color.secondary])
        .chartXScale(domain: 1...31).chartXAxis { AxisMarks(values: [1, 10, 20, 31]) }
        .chartYAxis { AxisMarks(values: .automatic(desiredCount: 3)) { value in
            AxisGridLine(); AxisValueLabel { Text(axisValue(metric, value.as(Double.self))) } } }
        .accessibilityLabel("Cumulative \(metric.title.lowercased()) this month compared with last month")
    }
}

struct MonthlyDetailView: View {
    let monthly: HomeCards.Monthly
    let sport: String?
    @State private var metric = HomeMetric.time
    var body: some View {
        List {
            Section {
                Picker("Metric", selection: $metric) {
                    ForEach(HomeMetric.allCases) { Text($0.title).tag($0) }
                }.pickerStyle(.segmented)
                NavigationLink("Explore other date ranges") { ProgressDetailView(sport: sport, initialMetric: metric, cumulative: true) }
                MonthlyChart(monthly: monthly, metric: metric).frame(height: 220).accessibilityIdentifier("monthlyChart")
            }
            Section {
                LabeledContent("This month", value: homeValue(metric, metric.value(monthly.thisMonthTotals)))
                LabeledContent("Last month to \(shortDate(monthly.sameDay))", value: homeValue(metric, metric.value(monthly.lastMonthSameDayTotals)))
                LabeledContent("All of last month", value: homeValue(metric, metric.value(monthly.lastMonthTotals)))
                missingNote(monthly.thisMonthTotals, metric: metric)
            } footer: { Text("Cumulative day by day. Use the sport filter on Home to compare one sport.") }
        }.navigationTitle("Monthly")
    }
}

// MARK: Training trend

/// Fitness and fatigue by day. Touch and hold, then slide, to read any day.
struct TrainingTrendChart: View {
    struct Day: Identifiable {
        let date: Date?
        let fitness, fatigue, form, load: Double?
        let id: String
        init(_ day: String, fitness: Double?, fatigue: Double?, form: Double?, load: Double?) {
            id = day; date = APIJSON.day(day)
            self.fitness = fitness; self.fatigue = fatigue; self.form = form; self.load = load
        }
    }

    private let days: [(date: Date, day: Day)]
    private let showsForm: Bool
    @State private var selection: Date?

    init(days: [Day], showsForm: Bool = false) {
        self.days = days.compactMap { day in day.date.map { ($0, day) } }
        self.showsForm = showsForm
    }

    private var selected: (date: Date, day: Day)? {
        guard let selection else { return nil }
        return days.min { abs($0.date.timeIntervalSince(selection)) < abs($1.date.timeIntervalSince(selection)) }
    }

    var body: some View {
        let selected = selected
        VStack(alignment: .leading, spacing: 8) {
            Chart {
                ForEach(days, id: \.day.id) { item in
                    if let value = item.day.fatigue {
                        LineMark(x: .value("Day", item.date), y: .value("Value", value), series: .value("Series", "Fatigue"))
                            .foregroundStyle(by: .value("Series", "Fatigue")).lineStyle(StrokeStyle(lineWidth: 1))
                    }
                    if let value = item.day.fitness {
                        LineMark(x: .value("Day", item.date), y: .value("Value", value), series: .value("Series", "Fitness"))
                            .foregroundStyle(by: .value("Series", "Fitness")).lineStyle(StrokeStyle(lineWidth: 2.5))
                    }
                }
                if let selected {
                    RuleMark(x: .value("Selected day", selected.date)).foregroundStyle(Color.gray).lineStyle(StrokeStyle(lineWidth: 1))
                        .annotation(position: .top, spacing: 4, overflowResolution: .init(x: .fit(to: .chart), y: .disabled)) { tip(selected) }
                    if let value = selected.day.fatigue { PointMark(x: .value("Selected day", selected.date), y: .value("Value", value)).foregroundStyle(.orange) }
                    if let value = selected.day.fitness { PointMark(x: .value("Selected day", selected.date), y: .value("Value", value)).foregroundStyle(Color.trailAccent) }
                }
            }
            .chartForegroundStyleScale(["Fitness": Color.trailAccent, "Fatigue": Color.orange])
            .modifier(TrendAxis(domain: domain, selection: $selection))
            .frame(height: 220)
            .padding(.top, 44) // room for the data tip, so the chart never moves while reading it
            .overlay(alignment: .topLeading) {
                if selected == nil { Text("Touch and hold, then slide to read a day").font(.caption).foregroundStyle(.secondary) }
            }
            if showsForm {
                Chart {
                    ForEach(days, id: \.day.id) { item in
                        if let value = item.day.form {
                            LineMark(x: .value("Day", item.date), y: .value("Form", value)).foregroundStyle(.secondary)
                        }
                    }
                    if let selected { RuleMark(x: .value("Selected day", selected.date)).foregroundStyle(Color.gray).lineStyle(StrokeStyle(lineWidth: 1)) }
                }
                .modifier(TrendAxis(domain: domain, selection: $selection))
                .frame(height: 110)
            }
        }
    }

    private var domain: ClosedRange<Date> {
        let first = days.first?.date ?? .now, last = days.last?.date ?? .now
        return first...max(last, first.addingTimeInterval(86_400))
    }

    private func tip(_ item: (date: Date, day: Day)) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(item.date.formatted(.dateTime.weekday(.abbreviated).month(.abbreviated).day().year())).font(.caption).bold()
            Text("Fitness \(value(item.day.fitness)) · Fatigue \(value(item.day.fatigue)) · Form \(value(item.day.form)) · Load \(value(item.day.load))")
                .font(.caption2).monospacedDigit()
        }
        .fixedSize()
        .padding(.horizontal, 8).padding(.vertical, 4)
        .foregroundStyle(Color(uiColor: .label))
        .background(Color(uiColor: .systemGray5), in: RoundedRectangle(cornerRadius: 8)) // materials draw black in charts
        .accessibilityElement(children: .combine)
        .accessibilityIdentifier("trendTip")
    }

    private func value(_ value: Double?) -> String { value.map { String(format: "%.0f", $0) } ?? "—" }
}

/// Shared date axis and hold-to-read selection for the trend charts.
private struct TrendAxis: ViewModifier {
    let domain: ClosedRange<Date>
    @Binding var selection: Date?
    func body(content: Content) -> some View {
        let long = domain.upperBound.timeIntervalSince(domain.lowerBound) > 400 * 86_400
        content
            .chartXScale(domain: domain)
            .chartXAxis {
                AxisMarks(values: .automatic(desiredCount: 4)) { _ in
                    AxisGridLine()
                    AxisValueLabel(format: long ? .dateTime.month(.abbreviated).year(.twoDigits) : .dateTime.month(.abbreviated).day())
                }
            }
            .chartXSelection(value: $selection)
    }
}
