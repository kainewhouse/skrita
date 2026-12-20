import SwiftUI
import Charts
import SkritaCore

struct TerrainCard: View {
    let terrain: TerrainSummary
    @State private var selected: Int?
    @State private var zoom = false
    private var visible: Range<Int> {
        guard zoom, terrain.legs.count > 8 else { return terrain.legs.indices }
        let first = min(max(index - 3, 0), terrain.legs.count - 8)
        return first..<(first + 8)
    }
    private var largest: Int { terrain.legs.indices.max { terrain.legs[$0].riseM < terrain.legs[$1].riseM } ?? 0 }
    private var index: Int { selected.flatMap { terrain.legs.indices.contains($0) ? $0 : nil } ?? largest }
    private let units = UnitSystem.saved()
    private func color(_ rise: Double) -> Color { rise > 0 ? .trailAccent : .blue }
    private func clock(_ leg: TerrainSummary.Leg) -> String {
        APIJSON.date(leg.start)?.formatted(date: .omitted, time: .shortened) ?? ""
    }
    var body: some View {
        let up = terrain.legs.filter { $0.riseM > 0 }.count
        let down = terrain.legs.count - up
        Section {
            VStack(alignment: .leading, spacing: 12) {
                HStack {
                    Label(up == 1 ? "1 climb" : "\(up) climbs", systemImage: "arrow.up.right")
                        .foregroundStyle(Color.trailAccent)
                    Spacer()
                    Label(down == 1 ? "1 descent" : "\(down) descents", systemImage: "arrow.down.right")
                        .foregroundStyle(.blue)
                }.font(.subheadline.bold())
                if terrain.legs.count > 1 {
                    if terrain.legs.count > 8 {
                        Picker("Leg window", selection: $zoom) {
                            Text("All legs").tag(false)
                            Text("Around selection").tag(true)
                        }.pickerStyle(.segmented)
                    }
                    Chart(visible, id: \.self) { i in
                        let rise = terrain.legs[i].riseM
                        BarMark(x: .value("Leg", i + 1), y: .value(units.elevationUnit, units.elevation(rise)))
                            .foregroundStyle(color(rise).opacity(index == i ? 1 : 0.53)).cornerRadius(3)
                    }
                    .chartXScale(domain: visible.lowerBound...(visible.upperBound + 1))
                    .chartXSelection(value: Binding<Int?>(get: { index + 1 }, set: { if let n = $0, (1...terrain.legs.count).contains(n) { selected = n - 1 } }))
                    .chartXAxis(.hidden)
                    .frame(height: 110)
                }
                let leg = terrain.legs[index]
                let title = up > 1 && index == largest && leg.riseM > 0 ? "Biggest climb" : leg.riseM > 0 ? "Climb" : "Descent"
                Text("\(title) · \(clock(leg))").font(.subheadline.bold())
                HStack {
                    stat("Net change", elevation(leg.riseM))
                    stat("Time", duration(leg.durationS))
                    stat("Vertical rate", elevation(abs(leg.verticalMPerHour)) + "/h")
                }
            }.padding(.vertical, 6).accessibilityIdentifier("terrainCard")
            if terrain.legs.count > 1 {
                DisclosureGroup("View all legs") {
                    ForEach(terrain.legs.indices, id: \.self) { i in
                        let leg = terrain.legs[i]
                        Button { selected = i } label: {
                            HStack {
                                Image(systemName: leg.riseM > 0 ? "arrow.up.right" : "arrow.down.right")
                                    .foregroundStyle(color(leg.riseM))
                                Text(clock(leg))
                                Spacer()
                                Text(elevation(leg.riseM))
                                Text(duration(leg.durationS))
                            }.font(.subheadline).monospacedDigit().foregroundStyle(.primary)
                        }.buttonStyle(.plain)
                    }
                }
            }
        } header: { Text("Terrain · estimated") }
        footer: {
            Text("Each leg changes at least \(elevation(terrain.reversalM)) over 30 seconds or more. Pauses and recording gaps break the profile. Smaller rolls still count toward your full elevation gain.")
            if terrain.total > terrain.legs.count { Text("Showing the first \(terrain.legs.count) of \(terrain.total) legs.") }
        }
    }
}

struct GarminActivityCard: View {
    let source: GarminSource
    private var v: [String: Double] { source.values }
    private var imperial: Bool { UnitSystem.saved() == .imperial }
    private var effect: String? {
        guard let text = source.effect else { return nil }
        return text == "VO2MAX" ? "VO₂ max" : text.replacingOccurrences(of: "_", with: " ").lowercased().capitalized
    }
    private func phaseColor(_ kind: String) -> Color {
        switch kind {
        case "run", "ski": return .trailAccent
        case "walk", "lift": return .blue
        default: return .orange
        }
    }
    var body: some View {
        Section {
            if !source.phases.isEmpty {
                VStack(alignment: .leading, spacing: 10) {
                    let total = source.phases.reduce(0) { $0 + $1.durationS }
                    GeometryReader { frame in
                        HStack(spacing: 0) {
                            ForEach(source.phases) { phase in
                                phaseColor(phase.kind).frame(width: frame.size.width * phase.durationS / max(1, total))
                            }
                        }.clipShape(Capsule())
                    }.frame(height: 10).accessibilityHidden(true)
                    ForEach(source.phases) { phase in
                        HStack {
                            Circle().fill(phaseColor(phase.kind)).frame(width: 8, height: 8)
                            Text(phase.kind.capitalized)
                            if let count = phase.count, ["ski", "lift"].contains(phase.kind) { Text("× \(Int(count))").foregroundStyle(.secondary) }
                            Spacer()
                            if let meters = phase.distanceM, meters > 0 { Text(distance(meters)).foregroundStyle(.secondary) }
                            Text(duration(phase.durationS)).bold()
                        }.font(.subheadline).monospacedDigit()
                    }
                }.padding(.vertical, 6)
            }
            if v["grit"] != nil || v["flow"] != nil || v["jumps"] != nil {
                VStack(alignment: .leading, spacing: 8) {
                    HStack {
                        if let grit = v["grit"] { stat("Grit", String(format: "%.1f", grit)) }
                        if let flow = v["flow"] { stat("Flow", String(format: "%.1f", flow)) }
                        if let jumps = v["jumps"] { stat("Jumps", "\(Int(jumps))") }
                    }
                    if v["grit"] != nil || v["flow"] != nil {
                        Text("Higher Grit means harder terrain. Lower Flow means a smoother ride.").font(.caption).foregroundStyle(.secondary)
                    }
                }
            }
            if let effect { LabeledContent("Training focus", value: effect) }
            if v["aerobic"] != nil || v["anaerobic"] != nil || v["training_load"] != nil {
                HStack {
                    if let aerobic = v["aerobic"] { stat("Aerobic", String(format: "%.1f", aerobic)) }
                    if let anaerobic = v["anaerobic"] { stat("Anaerobic", String(format: "%.1f", anaerobic)) }
                    if let load = v["training_load"] { stat("Garmin load", String(format: "%.0f", load)) }
                }.padding(.vertical, 4)
            }
            if v.keys.contains(where: { extraKeys.contains($0) }) || (v["stamina_start"] != nil && v["stamina_end"] != nil) {
                DisclosureGroup("More from the device") {
                    if let a = v["stamina_start"], let b = v["stamina_end"] {
                        LabeledContent("Potential stamina", value: "\(Int(a))% → \(Int(b))%")
                    }
                    if let battery = v["battery_change"] { LabeledContent("Body Battery change", value: String(format: "%+.0f", battery)) }
                    if let t = v["temperature_c"] {
                        LabeledContent("Sensor temperature", value: imperial ? String(format: "%.1f °F", t * 1.8 + 32) : String(format: "%.1f °C", t))
                    }
                    if let stride = v["stride_cm"] {
                        LabeledContent("Stride length", value: imperial ? String(format: "%.1f in", stride / 2.54) : String(format: "%.1f cm", stride))
                    }
                    if let z = v["vertical_cm"] {
                        LabeledContent("Vertical oscillation", value: imperial ? String(format: "%.1f in", z / 2.54) : String(format: "%.1f cm", z))
                    }
                    ForEach(measurements, id: \.0) { key, title, format in
                        if let value = v[key] { LabeledContent(title, value: String(format: format, value)) }
                    }
                }
            }
        } header: { Text("From Garmin") }
        footer: {
            Text("Garmin reports these values separately. Skrita uses its own method for training load and personal records.")
        }
    }
    private let measurements = [
        ("contact_ms", "Ground contact", "%.0f ms"), ("vertical_ratio", "Vertical ratio", "%.1f%%"),
        ("steps", "Steps", "%.0f"), ("normalized_w", "Normalized power", "%.0f W"),
        ("left_balance", "Left power", "%.1f%%"), ("right_balance", "Right power", "%.1f%%"),
        ("lengths", "Active lengths", "%.0f"), ("swolf", "SWOLF", "%.0f"),
        ("strokes", "Strokes", "%.0f"), ("sets", "Active sets", "%.0f"), ("reps", "Reps", "%.0f")
    ]
    private var extraKeys: Set<String> {
        Set(measurements.map(\.0) + ["temperature_c", "battery_change", "stride_cm", "vertical_cm"])
    }
}

struct GarminCoverageSection: View {
    @EnvironmentObject private var model: LibraryModel
    @State private var coverage: GarminCoverage?
    @State private var failed = false
    var body: some View {
        Section {
            NavigationLink { GarminTrendsView() } label: { Label("Garmin trends", systemImage: "waveform.path.ecg") }
            if let coverage {
                LabeledContent("Activity details", value: "\(coverage.details) of \(coverage.imports) files")
                LabeledContent("Data sets checked", value: "\(coverage.datasets)")
                if let date = coverage.lastAttempt.flatMap(APIJSON.date) {
                    LabeledContent("Last archive attempt") { Text(date, style: .relative) + Text(" ago") }
                }
                if coverage.errors > 0 { Text("\(coverage.errors) archive requests need a retry. Background sync will check again.").font(.caption) }
                if coverage.openChanges > 0 { Text("\(coverage.openChanges) differences with Garmin await review in Skrita’s web Settings.").font(.caption) }
            } else if failed { Button("Retry archive status") { Task { await load() } } }
            else { ProgressView() }
        } header: { Text("Garmin archive") }
        footer: { Text("One file may contain several activities. Older daily records can still be loading.") }
        .task(id: model.connectionGeneration) { await load() }
    }
    private func load() async {
        let generation = model.connectionGeneration
        coverage = nil; failed = false
        do {
            guard let client = model.segmentClient else { return }
            let value = try await client.garminCoverage()
            guard !Task.isCancelled, generation == model.connectionGeneration else { return }
            coverage = value
        } catch { if generation == model.connectionGeneration { failed = true } }
    }
}
