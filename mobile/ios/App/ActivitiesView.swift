import SwiftUI
import SkritaCore

/// Activities list: keyword/sport/date filters and progressive (infinite-scroll) pages.
/// Filtering and paging happen on the server when it advertises `activity_search`;
/// otherwise the same filters select from this phone's saved summaries.
struct ActivitiesView: View {
    @EnvironmentObject var model: LibraryModel
    @Environment(\.scenePhase) private var phase
    @AppStorage("compactActivityFeed") private var compactFeed = false
    @State private var anniversary: OnThisDay?
    @State private var today = Date()
    @State private var importing = false
    @State private var keyword = ""
    @State private var sport = ""
    @State private var datesOn = false
    @State private var from = Calendar.current.date(byAdding: .month, value: -1, to: HistoryWindow.today) ?? Date()
    @State private var to = HistoryWindow.today

    private var query: ActivitySearchQuery {
        let zone = TimeZone.current
        let (low, high) = from <= to ? (from, to) : (to, from)
        return ActivitySearchQuery(
            keyword: String(keyword.prefix(ActivitySearchQuery.maxKeywordLength)),
            sport: sport.isEmpty ? nil : sport,
            startFrom: datesOn ? ActivitySearchQuery.day(low, in: zone) : nil,
            startTo: datesOn ? ActivitySearchQuery.day(high, in: zone) : nil,
            timezone: zone.identifier)
    }

    var body: some View {
        List {
            if model.error != nil || model.isRefreshing || model.listSource == .saved || model.isDemo {
                Section { ConnectionBanner() }.listSectionSpacing(10)
            }
            if model.snapshot != nil || model.listLoaded {
                filters
                // One section per card leaves a visible gap between activities.
                ForEach(model.listed) { activity in
                    Section {
                        NavigationLink { ActivityView(activity: activity) } label: {
                            ActivityCard(activity: activity, compact: compactFeed)
                        }
                        .navigationLinkIndicatorVisibility(.hidden)
                        .listRowInsets(EdgeInsets())
                        .onAppear { model.loadMoreIfNeeded(after: activity) }
                    } header: {
                        if activity.id == model.listed.first?.id { total }
                    }
                    .listSectionSpacing(16)
                    if activity.id == model.listed.first?.id, !query.isFiltered,
                       model.listedQuery?.isFiltered == false, let anniversary, anniversary.activity.id != activity.id {
                        reminder(anniversary)
                    }
                }
                Section {
                    footer
                } header: {
                    if model.listed.isEmpty { total }
                } footer: {
                    VStack(alignment: .leading, spacing: 4) {
                        Text("Trophies count this activity's best efforts that are records in the current library, not achievements at the time it was recorded.")
                        if model.listSource == .saved {
                            Text("Searching the summaries saved on this phone.")
                        }
                        if model.listSource != .server, model.snapshot?.truncated == true {
                            Text("Showing the most recent 5,000 activities.")
                        }
                    }.font(.caption)
                }
            } else {
                ContentUnavailableView("No library loaded", systemImage: "figure.run", description: Text("Connect in Settings or explore the demo."))
            }
        }
        .navigationTitle("Activities")
        .searchable(text: $keyword, prompt: "Search activity names")
        .autocorrectionDisabled()
        .refreshable { await model.refresh() }
        .onChange(of: memoryScope) { anniversary = nil }
        .onChange(of: phase) { if phase == .active { today = Date() } }
        .onReceive(NotificationCenter.default.publisher(for: UIApplication.significantTimeChangeNotification)) { _ in today = Date() }
        .task(id: memoryKey) { await findAnniversary() }
        .task(id: query) {
            let next = query
            if model.listedQuery == next && model.listLoaded { return }
            // Debounce typing; superseded searches are ignored by the model.
            if model.listLoaded, next.keyword != model.query.keyword {
                try? await Task.sleep(nanoseconds: 300_000_000)
                guard !Task.isCancelled else { return }
            }
            Task { await model.search(next) }
        }
        .toolbar {
            Menu {
                Picker("Feed layout", selection: $compactFeed) {
                    Label("Full", systemImage: "map").tag(false)
                    Label("Compact", systemImage: "list.bullet").tag(true)
                }
            } label: { Label("Feed layout", systemImage: "rectangle.grid.1x2") }
                .accessibilityIdentifier("activityFeedLayout")
            if !model.isDemo {
                Button { importing = true } label: { Label("Import file", systemImage: "square.and.arrow.down") }
            }
        }
        .fileImporter(isPresented: $importing, allowedContentTypes: [.data], allowsMultipleSelection: false) { result in
            if case .success(let urls) = result, let url = urls.first { Task { await model.importFile(url) } }
        }
    }

    private var total: some View {
        Text(model.listTotal == 1 ? "1 activity" : "\(model.listTotal) activities")
            .font(.subheadline.weight(.semibold)).textCase(nil).accessibilityIdentifier("activityTotal")
    }

    @ViewBuilder private var filters: some View {
        Section {
            ViewThatFits(in: .horizontal) {
                HStack { sportPicker; Spacer(); dateToggle.fixedSize() }
                VStack(alignment: .leading, spacing: 10) { sportPicker; dateToggle }
            }
            if datesOn {
                DatePicker("From", selection: $from, in: ...to, displayedComponents: .date)
                DatePicker("To", selection: $to, in: from..., displayedComponents: .date)
            }
        }
    }

    private var sportPicker: some View {
        Picker("Sport", selection: $sport) {
            Text("All sports").tag("")
            ForEach(sports, id: \.self) { Text(sportName($0)).tag($0) }
        }.labelsHidden().pickerStyle(.menu).accessibilityIdentifier("sportFilter")
    }

    private var dateToggle: some View {
        Toggle("Date range", isOn: $datesOn).font(.subheadline).accessibilityIdentifier("dateFilter")
    }

    private var memoryScope: String {
        #if DEBUG
        if ProcessInfo.processInfo.arguments.contains("--uitest-anniversary") {
            return "testAnniversary." + model.connectionGeneration.uuidString
        }
        #endif
        return "onThisDay." + (model.snapshot?.library.capabilities.libraryId ?? "")
    }

    private var memoryDate: Date {
        #if DEBUG
        if ProcessInfo.processInfo.arguments.contains("--uitest-anniversary"),
           let january = APIJSON.date("2027-01-03T15:00:00Z") { return january }
        #endif
        return model.isDemo ? HistoryWindow.today : today
    }
    private var memoryKey: String {
        "\(model.nameEditEpoch)|\(memoryScope)|\(model.snapshot?.savedAt.timeIntervalSince1970 ?? 0)|\(ActivitySearchQuery.day(today, in: .current))|\(TimeZone.current.identifier)"
    }

    private func findAnniversary() async {
        guard let snapshot = model.snapshot else { anniversary = nil; return }
        let last = UserDefaults.standard.object(forKey: memoryScope + ".shown") as? Date
        let dismissed = UserDefaults.standard.object(forKey: memoryScope + ".dismissed") as? Date
        let now = memoryDate, zone = TimeZone.current
        let result = await Task.detached(priority: .utility) {
            OnThisDay.pick(from: snapshot.library.activities, now: now, zone: zone, lastShown: last, dismissed: dismissed)
        }.value
        guard !Task.isCancelled,
              UserDefaults.standard.object(forKey: memoryScope + ".dismissed") as? Date == dismissed else { return }
        anniversary = result
    }

    /// The demo's date never moves on, so it keeps nothing and shows its memory at every launch.
    private func remember(_ event: String) {
        if !model.isDemo { UserDefaults.standard.set(memoryDate, forKey: memoryScope + "." + event) }
    }

    private func reminder(_ memory: OnThisDay) -> some View {
        Section {
            HStack {
                Label("On this day", systemImage: "clock.arrow.circlepath")
                    .font(.headline).foregroundStyle(Color.trailMint)
                Spacer()
                Button {
                    remember("dismissed")
                    anniversary = nil
                } label: { Image(systemName: "xmark").frame(width: 44, height: 44) }
                    .buttonStyle(.plain).accessibilityLabel("Dismiss memory")
            }.listRowSeparator(.hidden)
                .listRowBackground(Color.trailPine)
            NavigationLink { ActivityView(activity: memory.activity) } label: {
                VStack(alignment: .leading, spacing: 6) {
                    Text(model.displayName(for: memory.activity)).font(.title3.bold())
                    let years = memory.years == 1 ? "1 year ago" : "\(memory.years) years ago"
                    Text("\(years) · \(sportName(memory.activity.presentationSport))").font(.subheadline)
                    if let meters = memory.activity.analysis?.metrics["distance_m"]?.value {
                        Text(distance(meters)).font(.headline.monospacedDigit()).foregroundStyle(Color.trailMint)
                    }
                }.padding(.bottom, 10)
            }.accessibilityIdentifier("anniversaryActivity")
                .listRowBackground(ContourBackground())
                .onAppear { remember("shown") }
        }.foregroundStyle(.white)
    }

    /// Keep a chosen sport listed even if the current page's counts omit it.
    private var sports: [String] {
        let choices = model.sportChoices
        return sport.isEmpty || choices.contains(sport) ? choices : choices + [sport]
    }

    @ViewBuilder private var footer: some View {
        if model.listed.isEmpty && model.listLoaded && !model.listLoading {
            if model.query.isFiltered {
                ContentUnavailableView.search
            } else {
                Text("No activities yet. Import FIT, GPX or TCX files or connect Garmin on the server.").font(.caption)
            }
        }
        if model.canLoadMore || model.listLoading {
            HStack {
                ProgressView()
                Text("Loading more activities").font(.caption).foregroundStyle(.secondary)
            }
            .accessibilityIdentifier("loadingMore")
            .onAppear { model.loadMoreIfNeeded(after: nil) }
        }
        if let error = model.listError {
            VStack(alignment: .leading, spacing: 6) {
                Text(error).font(.caption).foregroundStyle(.orange)
                if model.canLoadMore {
                    Button("Retry loading more") { model.loadMoreIfNeeded(after: nil) }
                }
            }
        }
    }
}
