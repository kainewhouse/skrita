import SwiftUI
import MapKit
import SkritaCore

struct SegmentEditor: View {
    let activityID: String
    let charts: ActivityCharts

    @EnvironmentObject private var model: LibraryModel
    @Environment(\.dismiss) private var dismiss
    @State private var start = 0
    @State private var end = 0
    @State private var name = ""
    @State private var saving = false
    @State private var saved = false
    @State private var errorMessage: String?

    let points: [ActivityChartPoint]

    init(activityID: String, charts: ActivityCharts, initialStart: Int?, initialEnd: Int?, suggestedName: String) {
        self.activityID = activityID
        self.charts = charts
        let gps = charts.points.filter { $0.latitude != nil && $0.longitude != nil }
        self.points = gps
        let best = Dictionary(grouping: gps.indices, by: { gps[$0].block }).values.max {
            let left = (gps[$0.last!].distanceM ?? 0) - (gps[$0.first!].distanceM ?? 0)
            let right = (gps[$1.last!].distanceM ?? 0) - (gps[$1.first!].distanceM ?? 0)
            return left == right ? $0.first! > $1.first! : left < right
        }
        let first = gps.firstIndex { $0.sampleIndex == initialStart } ?? best?.first ?? 0
        let last = gps.firstIndex { $0.sampleIndex == initialEnd } ?? best?.last ?? 0
        _start = State(initialValue: last > first ? first : 0)
        _end = State(initialValue: last > first ? last : max(0, gps.count - 1))
        _name = State(initialValue: suggestedName)
    }
    private var valid: Bool {
        guard points.count >= 2, end > start, points[start].block == points[end].block,
              let lo = points[start].distanceM, let hi = points[end].distanceM else { return false }
        return hi - lo >= 50
    }
    private var selection: [ActivityChartPoint] {
        guard !points.isEmpty, start <= end, end < points.count else { return [] }
        let lower = points[start].sampleIndex, upper = points[end].sampleIndex
        return charts.points.filter { $0.sampleIndex >= lower && $0.sampleIndex <= upper }
    }
    private func sections(_ input: [ActivityChartPoint]) -> [[ActivityChartPoint]] {
        var result: [[ActivityChartPoint]] = []
        var current: [ActivityChartPoint] = []
        for point in input {
            guard point.latitude != nil, point.longitude != nil else {
                if current.count > 1 { result.append(current) }
                current = []
                continue
            }
            if let last = current.last, last.block != point.block {
                if current.count > 1 { result.append(current) }
                current = []
            }
            current.append(point)
        }
        if current.count > 1 { result.append(current) }
        return result
    }
    private func coordinate(_ point: ActivityChartPoint) -> CLLocationCoordinate2D {
        CLLocationCoordinate2D(latitude: point.latitude!, longitude: point.longitude!)
    }
    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 20) {
                    if points.count >= 2 {
                        Map {
                            ForEach(Array(sections(charts.points).enumerated()), id: \.offset) { _, section in
                                MapPolyline(coordinates: section.map(coordinate)).stroke(.gray.opacity(0.55), lineWidth: 3)
                            }
                            ForEach(Array(sections(selection).enumerated()), id: \.offset) { _, section in
                                MapPolyline(coordinates: section.map(coordinate)).stroke(Color.trailAccent, lineWidth: 5)
                            }
                            Annotation("Start", coordinate: coordinate(points[start])) { marker("S", .green) }
                            Annotation("Finish", coordinate: coordinate(points[end])) { marker("F", .orange) }
                        }
                        .frame(height: 300).clipShape(RoundedRectangle(cornerRadius: 18))
                        if valid, let low = points[start].distanceM, let high = points[end].distanceM {
                            Label(distance(high - low) + " selected", systemImage: "point.topleft.down.to.point.bottomright.curvepath")
                                .font(.headline).foregroundStyle(Color.trailAccent)
                        } else {
                            Text("Choose at least 50 m within one continuous GPS section.").foregroundStyle(.orange)
                        }
                        control("Start", value: $start, range: 0...max(0, end - 1))
                        control("Finish", value: $end, range: min(start + 1, points.count - 1)...(points.count - 1))
                        TextField("Segment name", text: $name).textFieldStyle(.roundedBorder)
                            .accessibilityIdentifier("segmentName")
                        Text("Segments must be at least 50 m and follow a continuous recorded path. Matches are provisional and may need review.")
                            .font(.footnote).foregroundStyle(.secondary)
                    } else {
                        ContentUnavailableView("No route available", systemImage: "map", description: Text("This activity needs a recorded route to create a segment."))
                    }
                }.padding()
            }
            .navigationTitle("Create segment")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() }.disabled(saving) }
                ToolbarItem(placement: .confirmationAction) {
                    Button(saving ? "Saving…" : "Save") { Task { await save() } }
                        .disabled(saving || saved || !valid || name.unicodeScalars.count > 200 || name.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                }
            }
            .interactiveDismissDisabled(saving)
            .onChange(of: model.connectionGeneration) { dismiss() }
            .alert("Segment created", isPresented: $saved) {
                Button("Done") { dismiss() }
            } message: { Text("Matching activities will be processed. Matches are provisional and may need review.") }
            .alert("Couldn’t create segment", isPresented: Binding(get: { errorMessage != nil }, set: { if !$0 { errorMessage = nil } })) {
                Button("OK", role: .cancel) { errorMessage = nil }
            } message: { Text(errorMessage ?? "") }
        }
    }
    private func marker(_ text: String, _ color: Color) -> some View {
        Text(text).font(.caption.bold()).foregroundStyle(.white).padding(7).background(color, in: Circle()).shadow(radius: 2)
    }
    private func control(_ title: String, value: Binding<Int>, range: ClosedRange<Int>) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack {
                Text(title).font(.headline)
                Spacer()
                Text(distance(points[value.wrappedValue].distanceM)).foregroundStyle(.secondary)
            }
            HStack {
                Button { value.wrappedValue = max(range.lowerBound, value.wrappedValue - 1) } label: { Image(systemName: "minus.circle") }
                    .accessibilityLabel("Move \(title.lowercased()) backward")
                if range.lowerBound < range.upperBound {
                    Slider(value: Binding(get: { Double(value.wrappedValue) }, set: { value.wrappedValue = Int($0.rounded()) }), in: Double(range.lowerBound)...Double(range.upperBound), step: 1)
                        .accessibilityLabel(title)
                }
                Button { value.wrappedValue = min(range.upperBound, value.wrappedValue + 1) } label: { Image(systemName: "plus.circle") }
                    .accessibilityLabel("Move \(title.lowercased()) forward")
            }
        }
    }
    private func save() async {
        guard let client = model.segmentClient, !saving, !saved, points.count >= 2 else { return }
        guard selection.allSatisfy({ $0.latitude != nil && $0.longitude != nil && $0.block == selection.first?.block }) else {
            errorMessage = "Choose a continuous portion of the recorded route."
            return
        }
        let generation = model.connectionGeneration
        saving = true
        defer { saving = false }
        do {
            try await client.createSegment(activityID: activityID, startIndex: points[start].sampleIndex, endIndex: points[end].sampleIndex, name: name.trimmingCharacters(in: .whitespacesAndNewlines), expectedStreamHash: charts.streamHash, expectedSport: charts.sport)
            guard generation == model.connectionGeneration else { dismiss(); return }
            saved = true
            await model.segmentsDidChange()
        } catch {
            guard generation == model.connectionGeneration else { dismiss(); return }
            if let api = error as? APIError, api == .http(422) || api == .http(400) {
                errorMessage = "Choose a continuous route at least 50 m long and check the name."
            } else if let api = error as? APIError, api == .http(409) {
                errorMessage = "The activity changed. Refresh it and try again."
            } else { errorMessage = model.describe(error) }
        }
    }
}

struct SegmentEditorLoader: View {
    let activityID: String
    let startIndex: Int?
    let endIndex: Int?
    let suggestedName: String
    let expectedHash: String?
    @EnvironmentObject private var model: LibraryModel
    @Environment(\.dismiss) private var dismiss
    @State private var charts: ActivityCharts?
    @State private var error: String?

    var body: some View {
        Group {
            if let charts {
                SegmentEditor(activityID: activityID, charts: charts, initialStart: startIndex,
                              initialEnd: endIndex, suggestedName: suggestedName)
            } else if let error {
                VStack(spacing: 16) {
                    Text(error)
                    Button("Close") { dismiss() }
                }.padding()
            } else { ProgressView("Loading route") }
        }
        .task {
            guard let client = model.segmentClient else { dismiss(); return }
            let generation = model.connectionGeneration
            do {
                let chart = try await client.segmentGeometry(activityID, startIndex: startIndex, endIndex: endIndex)
                guard model.connectionGeneration == generation else { dismiss(); return }
                guard expectedHash == nil || chart.streamHash == expectedHash else {
                    error = "The recording changed. Scan again to update suggestions."
                    return
                }
                charts = chart
            } catch { self.error = model.describe(error) }
        }
    }
}
