import SwiftUI
import SkritaCore

/// Foreground presentation of the server's calendar buckets; dates are never rebucketed on device.
struct TrainingLogView: View {
    @EnvironmentObject var model: LibraryModel
    @Environment(\.dynamicTypeSize) private var dynamicType
    @State private var year = Calendar.current.component(.year, from: Date())
    @State private var month = Calendar.current.component(.month, from: Date())
    @State private var yearInput = ""
    @State private var sport: String?
    @State private var showYear = false
    @State private var byTime = false
    @State private var log: TrainingLogResponse?
    @State private var calendar: TrainingCalendarResponse?
    @State private var error: String?
    @State private var loading = false
    @State private var request = UUID()
    @State private var openActivityId: String?
    @FocusState private var yearFieldFocused: Bool

    private var reloadKey: String {
        "\(model.nameEditEpoch)|\(model.connectionGeneration)|\(year)|\(month)|\(sport ?? "all")|\(showYear)"
    }

    var body: some View {
        List {
            if model.isDemo {
                Section { Text("The training calendar is available when connected to a compatible server. The demo has no calendar data.").foregroundStyle(.secondary) }
            } else if !model.supportsTrainingLog {
                Section { ContentUnavailableView("Training log needs a newer server", systemImage: "calendar", description: Text("Connect to an updated Skrita server to browse the calendar.")) }
            } else {
                Section {
                    Picker("View", selection: $showYear) {
                        Text("Weeks").tag(false); Text("Year").tag(true)
                    }.pickerStyle(.segmented).accessibilityIdentifier("trainingViewPicker")
                    HStack {
                        Button { year = max(2, year - 1) } label: { Image(systemName: "chevron.left") }
                            .accessibilityLabel("Previous year")
                        Spacer()
                        Text(String(year)).font(.headline).monospacedDigit().accessibilityIdentifier("trainingYear")
                        Spacer()
                        Button { year = min(9998, year + 1) } label: { Image(systemName: "chevron.right") }
                            .accessibilityLabel("Next year")
                    }
                    HStack {
                        TextField("Jump to year", text: $yearInput).keyboardType(.numberPad).focused($yearFieldFocused)
                            .accessibilityIdentifier("trainingYearField")
                        Button("Go") {
                            yearFieldFocused = false
                            if let target = Int(yearInput), (2...9998).contains(target) { year = target; yearInput = "" }
                        }.disabled(Int(yearInput).map { !(2...9998).contains($0) } ?? true)
                            .accessibilityIdentifier("trainingYearGo")
                    }
                    if !showYear {
                        Picker("Month", selection: $month) {
                            ForEach(1...12, id: \.self) { value in Text(Calendar.current.monthSymbols[value - 1]).tag(value) }
                        }.accessibilityIdentifier("trainingMonthPicker")
                        Picker("Bubble size", selection: $byTime) {
                            Text("Distance").tag(false); Text("Time").tag(true)
                        }.pickerStyle(.segmented)
                    }
                    let sports = showYear ? calendar?.sports : log?.sports
                    if let sports, !sports.isEmpty {
                        Picker("Sport", selection: $sport) {
                            Text("All sports").tag(nil as String?)
                            ForEach(sports) { Text(sportName($0.sport)).tag(Optional($0.sport)) }
                        }
                    }
                } footer: { Text("Tag filters are not available yet.") }
                if let error { Section { Text(error).font(.caption).foregroundStyle(.orange) } }
                if loading { Section { ProgressView("Loading calendar") } }
                if showYear, let calendar {
                    annual(calendar)
                } else if !showYear, let log {
                    weekly(log)
                }
            }
        }
        .navigationTitle("Training log")
        .navigationDestination(item: $openActivityId) { id in
            if let summary = model.activity(id: id) { ActivityView(activity: summary) }
        }
        .task(id: reloadKey) { await load() }
    }

    @ViewBuilder private func weekly(_ data: TrainingLogResponse) -> some View {
        Section {
            totals(data.totals)
            notes(data.totals, timezone: data.timezone, pending: data.pendingAnalysisCount, undated: data.excludedUndatedCount)
        } header: { Text("Month totals") } footer: { Text("Week totals include the full Monday–Sunday week, including days outside this month. PRs reflect the current library.") }
        ForEach(data.weeks) { week in
            Section {
                // Seven equal columns fit the row, so no weekday (e.g. Saturday) hides off-screen.
                if dynamicType.isAccessibilitySize {
                    ForEach(week.days) { day in accessibleDay(day) }
                } else {
                    HStack(alignment: .top, spacing: 2) {
                        ForEach(week.days) { day in dayColumn(day) }
                    }
                }
            } header: {
                Text("\(dayRange(week.start, week.end)) · \(homeValue(byTime ? .time : .distance, byTime ? week.totals.durationS : week.totals.distanceM))")
            }
        }
    }

    private func accessibleDay(_ day: TrainingLogDay) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(shortDate(day.date)).font(.headline)
            if day.activities.isEmpty { Text("No activities").foregroundStyle(.secondary) }
            ForEach(day.activities) { activity in
                let amount = byTime ? activity.durationS : activity.distanceM
                let name = model.displayName(id: activity.id, fallback: activity.name)
                let sport = model.activity(id: activity.id)?.presentationSport ?? activity.sport
                let label = "\(name), \(sportName(sport)), \(homeValue(byTime ? .time : .distance, amount))\(byTime && activity.durationBasis == "elapsed" ? ", elapsed" : "")"
                if model.activity(id: activity.id) != nil {
                    Button { openActivityId = activity.id } label: {
                        Label(label, systemImage: "figure.run").frame(maxWidth: .infinity, alignment: .leading)
                    }.buttonStyle(.plain).accessibilityHint("Opens activity details")
                        .accessibilityIdentifier("trainingBubble_\(activity.id)")
                } else {
                    Text(label).accessibilityHint("Details are not in the loaded library snapshot. Refresh to load them.")
                        .accessibilityIdentifier("trainingBubble_\(activity.id)")
                }
            }
            if day.truncated > 0 { Text("+\(day.truncated) more activities").foregroundStyle(.secondary) }
        }.frame(maxWidth: .infinity, alignment: .leading).opacity(day.inMonth ? 1 : 0.5)
    }

    private func dayColumn(_ day: TrainingLogDay) -> some View {
        VStack(spacing: 5) {
            Text(shortDate(day.date)).font(.caption2.bold()).lineLimit(1).minimumScaleFactor(0.6)
            ForEach(day.activities) { activity in
                let amount = byTime ? activity.durationS : activity.distanceM
                let size = CGFloat(min(35, max(12, 12 + sqrt(max(0, amount ?? 0)) / (byTime ? 4 : 8))))
                let name = model.displayName(id: activity.id, fallback: activity.name)
                let sport = model.activity(id: activity.id)?.presentationSport ?? activity.sport
                let label = "\(name), \(sportName(sport)), \(homeValue(byTime ? .time : .distance, amount))\(byTime && activity.durationBasis == "elapsed" ? ", elapsed" : "")"
                let bubble = VStack(spacing: 2) {
                    Circle().fill(sportColor(sport)).frame(width: size, height: size)
                    Text(name).font(.system(size: 9)).lineLimit(3).multilineTextAlignment(.center).minimumScaleFactor(0.8)
                    if amount == nil { Text("Unknown").font(.system(size: 9)).foregroundStyle(.secondary) }
                    if byTime && activity.durationBasis == "elapsed" { Text("Elapsed").font(.system(size: 9)).foregroundStyle(.secondary) }
                }.frame(maxWidth: .infinity).contentShape(Rectangle())
                // A plain Button (not a row-level NavigationLink) so only the tapped bubble navigates.
                if model.activity(id: activity.id) != nil {
                    Button { openActivityId = activity.id } label: { bubble }
                        .buttonStyle(.plain)
                        .accessibilityLabel(label)
                        .accessibilityHint("Opens activity details")
                        .accessibilityIdentifier("trainingBubble_\(activity.id)")
                } else {
                    bubble
                        .accessibilityElement(children: .ignore)
                        .accessibilityLabel(label)
                        .accessibilityHint("Details are not in the loaded library snapshot. Refresh to load them.")
                        .accessibilityIdentifier("trainingBubble_\(activity.id)")
                }
            }
            if day.truncated > 0 { Text("+\(day.truncated) more").font(.system(size: 9)) }
            if day.activities.isEmpty { Text("–").foregroundStyle(.secondary) }
        }
        .frame(maxWidth: .infinity, alignment: .top)
        .opacity(day.inMonth ? 1 : 0.5)
    }

    @ViewBuilder private func annual(_ data: TrainingCalendarResponse) -> some View {
        Section("Year totals") {
            totals(data.totals)
            notes(data.totals, timezone: data.timezone, pending: data.pendingAnalysisCount, undated: data.excludedUndatedCount)
            Text("PRs are best efforts in the current library, not achievements at activity time.").font(.caption).foregroundStyle(.secondary)
        }
        Section {
            LazyVGrid(columns: Array(repeating: GridItem(.flexible()), count: dynamicType.isAccessibilitySize ? 1 : 2), spacing: 12) {
                ForEach(data.months) { item in
                    Button {
                        month = item.month; showYear = false
                    } label: {
                        VStack(alignment: .leading, spacing: 7) {
                            Text(Calendar.current.monthSymbols[item.month - 1]).font(.headline)
                            Text(homeValue(.time, item.totals.durationS)).font(.subheadline)
                            let maxValue = max(1, item.days.map { $0.totals.durationS }.max() ?? 0)
                            HStack(alignment: .bottom, spacing: 1) {
                                ForEach(item.days) { day in
                                    dailyBar(day, maximum: maxValue)
                                }
                            }.frame(height: 32, alignment: .bottom).accessibilityHidden(true)
                        }.frame(maxWidth: .infinity, alignment: .leading).padding(8)
                            .contentShape(Rectangle())
                    }.buttonStyle(.plain)
                    .accessibilityLabel("\(Calendar.current.monthSymbols[item.month - 1]), \(homeValue(.time, item.totals.durationS)), \(item.totals.count) activities")
                    .accessibilityIdentifier("trainingMonth_\(item.month)")
                }
            }
        } header: { Text("Months") } footer: { Text("Bars show daily time. Tap a month for its weekly log.") }
    }

    private func dailyBar(_ day: TrainingCalendarResponse.Day, maximum: Double) -> some View {
        let color: Color = day.totals.count > 0 ? .green : .secondary.opacity(0.2)
        let height: CGFloat = max(2, CGFloat(day.totals.durationS / maximum) * 32)
        return Rectangle().fill(color).frame(maxWidth: .infinity).frame(height: height)
    }

    private func totals(_ total: TrainingLogTotals) -> some View {
        LazyVGrid(columns: Array(repeating: GridItem(.flexible(), alignment: .leading), count: dynamicType.isAccessibilitySize ? 2 : 4)) {
            totalStat("time", "Time", homeValue(.time, total.durationS))
            totalStat("distance", "Distance", homeValue(.distance, total.distanceM))
            totalStat("activities", "Activities", String(total.count))
            totalStat("prs", "PRs", String(total.prCount))
        }
    }

    private func totalStat(_ key: String, _ title: String, _ value: String) -> some View {
        stat(title, value)
            .accessibilityElement(children: .ignore)
            .accessibilityLabel("\(title), \(value)")
            .accessibilityIdentifier("trainingTotal_\(key)")
    }

    @ViewBuilder private func notes(_ total: TrainingLogTotals, timezone: String, pending: Int, undated: Int) -> some View {
        Text("Days in \(timezone). Time uses moving time when available, otherwise elapsed time.").font(.caption).foregroundStyle(.secondary)
        if total.missing.distanceM > 0 || total.missing.durationS > 0 {
            Text("Totals include known values only; \(total.missing.distanceM) activities lack distance and \(total.missing.durationS) lack time.").font(.caption).foregroundStyle(.secondary)
        }
        if pending > 0 || undated > 0 {
            Text("\(pending) activities await analysis; \(undated) undated activities are excluded.").font(.caption).foregroundStyle(.secondary)
        }
    }

    private func load() async {
        let token = UUID(); request = token
        guard !model.isDemo, model.supportsTrainingLog else { log = nil; calendar = nil; loading = false; return }
        loading = true; error = nil
        // Clear old values so a previous filter or connection cannot be mistaken for this request.
        log = nil; calendar = nil
        do {
            if showYear {
                let result = try await model.trainingCalendar(year: year, sport: sport)
                guard request == token, !Task.isCancelled else { return }
                calendar = result
            } else {
                let result = try await model.trainingLog(year: year, month: month, sport: sport)
                guard request == token, !Task.isCancelled else { return }
                log = result
            }
        } catch {
            guard request == token, !Task.isCancelled else { return }
            if case APIError.cancelled = error { return }
            self.error = model.describe(error)
        }
        if request == token { loading = false }
    }
}
