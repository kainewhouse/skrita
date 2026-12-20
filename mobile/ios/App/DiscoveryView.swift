import SwiftUI
import MapKit
import Charts
import SkritaCore

struct DiscoveryView: View {
    @EnvironmentObject private var model: LibraryModel
    @State private var result: DiscoveryResults?
    @State private var error: String?
    @State private var selection = 0
    @State private var sport = ""
    @State private var requesting = false

    private var items: [DiscoveryItem] {
        let list = selection == 0 ? result?.suggestions ?? [] : result?.routes ?? []
        return sport.isEmpty ? list : list.filter { $0.sport == sport }
    }

    var body: some View {
        List {
            if let result {
                Section {
                    VStack(alignment: .leading, spacing: 10) {
                        Text("Your recurring paths").font(.headline)
                        HStack {
                            tally(result.suggestions.count, "Suggestions")
                            tally(result.routes.count, "Routes")
                            tally(result.scannedCount, "Scanned")
                        }
                        if result.generatedAt != nil {
                            Text("\(result.usableCount) activities had a continuous GPS stretch of at least 300 m.")
                                .font(.caption).foregroundStyle(.white.opacity(0.84))
                        }
                    }.padding(.vertical, 8).foregroundStyle(.white).listRowBackground(ContourBackground())
                    if result.scanning == true || requesting {
                        ProgressView("Scanning history on your server…")
                    } else if result.stale || result.generatedAt == nil || result.scanFailed == true {
                        Button(result.generatedAt == nil ? "Scan activity history" : "Update suggestions") {
                            Task { await scan() }
                        }
                    }
                    if result.scanFailed == true { Text("Scan failed. The last successful scan is still available.").font(.caption) }
                    if let error { Text(error).font(.caption).foregroundStyle(.orange) }
                } footer: {
                    Text(selection == 0
                         ? "At least three outings follow each suggestion in the same direction. Counts are provisional. Open one to review the matches or save a segment."
                         : "Whole routes group outings with similar starts, finishes and paths in the same direction.")
                }
                Section {
                    Picker("Explore", selection: $selection) {
                        Text("Suggestions").tag(0)
                        Text("Routes").tag(1)
                    }.pickerStyle(.segmented)
                    Picker("Sport", selection: $sport) {
                        Text("All sports").tag("")
                        ForEach(Array(Set((result.routes + result.suggestions).map(\.sport))).sorted(), id: \.self) { value in
                            Text(sportName(value)).tag(value)
                        }
                    }
                }
                if items.isEmpty {
                    Section {
                        ContentUnavailableView(selection == 0 ? "No suggestions yet" : "No repeated routes yet",
                                               systemImage: "map",
                                               description: Text("Try another sport or scan your library for repeated paths."))
                    }
                }
                ForEach(items) { item in
                    Section {
                        NavigationLink { DiscoveryRouteView(item: item) } label: { DiscoveryCard(item: item) }
                            .navigationLinkIndicatorVisibility(.hidden)
                            .accessibilityIdentifier(selection == 0 ? "segmentSuggestion" : "routeGroup")
                    }
                }
            } else if let error {
                Section {
                    Text(error)
                    Button("Try again") { Task { await load() } }
                }
            } else {
                ProgressView("Loading discovery")
            }
        }
        .navigationTitle("Explore routes")
        .refreshable { await load() }
        .task(id: model.connectionGeneration) { result = nil; await load() }
        .task(id: result?.scanning) {
            while result?.scanning == true && !Task.isCancelled {
                do { try await Task.sleep(for: .seconds(8)) } catch { return }
                await load()
                if error != nil { break }
            }
        }
    }

    private func tally(_ count: Int, _ title: String) -> some View {
        VStack(alignment: .leading) {
            Text("\(count)").font(.system(.title, design: .rounded, weight: .bold)).foregroundStyle(Color.trailMint)
            Text(title).font(.caption.weight(.medium))
        }.frame(maxWidth: .infinity, alignment: .leading)
    }

    private func scan() async {
        guard let client = model.segmentClient, !requesting else { return }
        requesting = true
        defer { requesting = false }
        do {
            try await client.scanHistory()
            await load()
        } catch { self.error = model.describe(error) }
    }

    private func load() async {
        let generation = model.connectionGeneration
        guard let client = model.segmentClient else {
            error = "Connect to your library to explore routes."
            return
        }
        do {
            let value = try await client.discovery()
            guard generation == model.connectionGeneration else { return }
            result = value
            error = nil
        } catch {
            guard generation == model.connectionGeneration else { return }
            self.error = model.describe(error)
        }
    }
}

private struct DiscoveryCard: View {
    let item: DiscoveryItem
    private var coordinates: [CLLocationCoordinate2D] {
        item.points.map { .init(latitude: $0.latitude, longitude: $0.longitude) }
    }
    private var years: String? {
        guard let first = item.firstYear, let last = item.lastYear else { return nil }
        return first == last ? String(first) : "\(first)–\(last)"
    }
    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack {
                SportBadge(sport: item.sport)
                VStack(alignment: .leading) {
                    Text(item.title).font(.headline)
                    Text(sportName(item.sport)).font(.caption).foregroundStyle(.secondary)
                }
                Spacer()
                Image(systemName: "chevron.right").font(.caption.bold()).foregroundStyle(.secondary)
            }
            HStack(spacing: 14) {
                Label(distance(item.distanceM), systemImage: "point.topleft.down.curvedto.point.bottomright.up")
                Label("\(Set(item.activityIds).count) outings", systemImage: "repeat")
                if let years { Text(years) }
            }.font(.caption.weight(.semibold)).foregroundStyle(.secondary)
            if let rise = item.riseM {
                Text("\(rise > 0 ? "+" : "")\(elevation(rise)) net · \(String(format: "%.1f", rise * 100 / item.distanceM))% average grade")
                    .font(.subheadline.weight(.medium)).foregroundStyle(Color.trailAccent)
            }
            if coordinates.count > 1 {
                RouteMap(points: coordinates, sections: [coordinates], preview: true, aerial: .constant(false))
                    .frame(height: 160).clipShape(RoundedRectangle(cornerRadius: 12))
                    .accessibilityLabel("Route preview")
            }
        }.padding(.vertical, 5)
    }
}

private struct DiscoveryRouteView: View {
    @EnvironmentObject private var model: LibraryModel
    let item: DiscoveryItem
    @State private var editing = false
    var body: some View {
        List {
            Section { DiscoveryCard(item: item) }
            if item.kind != "route" {
                Section {
                    if model.supportsSegmentResults {
                        NavigationLink {
                            SegmentResultsView(segmentID: item.id, suggested: true, initialEffortID: nil)
                        } label: { Label("Your results", systemImage: "chart.xyaxis.line") }
                        .accessibilityIdentifier("suggestionResults")
                    }
                    Button { editing = true } label: {
                        Label("Review and create segment", systemImage: "point.topleft.down.to.point.bottomright.curvepath")
                    }.accessibilityIdentifier("reviewSegment")
                } footer: {
                    Text("You can adjust both ends and the name. Saving starts a fresh comparison against your history.")
                }
            }
            if let months = item.monthCounts, months.count == 12 {
                Section("Outings by month · all years") {
                    Chart(months.indices, id: \.self) { index in
                        BarMark(x: .value("Month", index), y: .value("Outings", months[index]))
                            .cornerRadius(3).foregroundStyle(months[index] == months.max() ? Color.trailAccent : Color.trailAccent.opacity(0.45))
                    }
                    .chartXAxis {
                        AxisMarks(values: Array(months.indices)) { value in
                            AxisValueLabel { Text(Calendar.current.veryShortMonthSymbols[value.index]) }
                        }
                    }
                    .frame(height: 126)
                }
            }
            Section("Activities") {
                ForEach(item.activityIds, id: \.self) { id in
                    if let activity = model.activity(id: id) {
                        NavigationLink { ActivityView(activity: activity) } label: {
                            VStack(alignment: .leading) {
                                Text(model.displayName(for: activity))
                                if let date = activity.startDate {
                                    Text(date.formatted(date: .abbreviated, time: .omitted))
                                        .font(.caption).foregroundStyle(.secondary)
                                }
                            }
                        }
                    } else {
                        Text("Activity outside saved summaries").foregroundStyle(.secondary)
                    }
                }
            }
        }.navigationTitle(item.title).navigationBarTitleDisplayMode(.inline)
        .sheet(isPresented: $editing) {
            SegmentEditorLoader(activityID: item.activityId, startIndex: item.startIndex,
                                endIndex: item.endIndex, suggestedName: "\(item.title) · \(distance(item.distanceM))",
                                expectedHash: item.streamHash)
        }
    }
}
