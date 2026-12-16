import SwiftUI
import SkritaCore

/// Activities list: keyword/sport/date filters and progressive (infinite-scroll) pages.
/// Filtering and paging happen on the server when it advertises `activity_search`;
/// otherwise the same filters select from this phone's saved summaries.
struct ActivitiesView: View {
    @EnvironmentObject var model: LibraryModel
    @State private var importing = false
    @State private var keyword = ""
    @State private var sport = ""
    @State private var datesOn = false
    @State private var from = Calendar.current.date(byAdding: .month, value: -1, to: Date()) ?? Date()
    @State private var to = Date()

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
            Section { ConnectionBanner() }
            if model.snapshot != nil || model.listLoaded {
                filters
                // One section per card leaves a visible gap between activities.
                ForEach(model.listed) { activity in
                    Section {
                        NavigationLink { ActivityView(activity: activity) } label: {
                            ActivityCard(activity: activity)
                        }
                        .onAppear { model.loadMoreIfNeeded(after: activity) }
                    } header: {
                        if activity.id == model.listed.first?.id { total }
                    }
                    .listSectionSpacing(12)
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
            if !model.isDemo {
                Button { importing = true } label: { Label("Import file", systemImage: "square.and.arrow.down") }
            }
        }
        .fileImporter(isPresented: $importing, allowedContentTypes: [.data], allowsMultipleSelection: false) { result in
            if case .success(let urls) = result, let url = urls.first { Task { await model.importFile(url) } }
        }
    }

    private var total: some View {
        Text(model.listTotal == 1 ? "1 activity" : "\(model.listTotal) activities").accessibilityIdentifier("activityTotal")
    }

    @ViewBuilder private var filters: some View {
        Section {
            Picker("Sport", selection: $sport) {
                Text("All sports").tag("")
                ForEach(sports, id: \.self) { Text(sportName($0)).tag($0) }
            }
            .accessibilityIdentifier("sportFilter")
            Toggle("Date range", isOn: $datesOn).accessibilityIdentifier("dateFilter")
            if datesOn {
                DatePicker("From", selection: $from, in: ...to, displayedComponents: .date)
                DatePicker("To", selection: $to, in: from..., displayedComponents: .date)
            }
        }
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
