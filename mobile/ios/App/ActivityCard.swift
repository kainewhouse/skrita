import SwiftUI
import MapKit
import SkritaCore

struct ActivityCard: View {
    @EnvironmentObject private var model: LibraryModel
    let activity: ActivitySummary
    @State private var preview: ActivityPreview?
    @State private var loading = true

    private var metrics: [String: Metric] { activity.analysis?.metrics ?? [:] }
    private var foot: Bool { ["running", "trail_running", "walking", "hiking", "indoor_running"].contains(activity.sport) }
    private var sections: [[CLLocationCoordinate2D]] {
        var result: [[CLLocationCoordinate2D]] = []
        var current: [CLLocationCoordinate2D] = []
        var block: Int?
        for point in preview?.points ?? [] {
            if let block, block != point.block {
                if current.count > 1 { result.append(current) }
                current = []
            }
            current.append(CLLocationCoordinate2D(latitude: point.latitude, longitude: point.longitude))
            block = point.block
        }
        if current.count > 1 { result.append(current) }
        return result
    }
    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            VStack(alignment: .leading, spacing: 4) {
                Text(activity.name).font(.headline).foregroundStyle(.primary)
                HStack(spacing: 8) {
                    Text("\(sportName(activity.sport)) · \(activity.startDate?.formatted(date: .abbreviated, time: .shortened) ?? "Date unavailable")")
                        .font(.caption).foregroundStyle(.secondary)
                    Spacer(minLength: 0)
                    if let records = activity.prCount, records > 0, activity.analysis != nil {
                        Label("\(records)", systemImage: "trophy.fill")
                            .font(.caption).fontWeight(.semibold).foregroundStyle(.orange)
                            .accessibilityElement(children: .ignore)
                            .accessibilityLabel(records == 1 ? "1 current library record" : "\(records) current library records")
                            .accessibilityIdentifier("activityCardPRs")
                    }
                }
            }
            HStack(alignment: .top, spacing: 12) {
                stat("Distance", distance(metrics["distance_m"]?.value))
                stat("Moving", duration(metrics["moving_time_s"]?.value))
                stat("Elevation", number(metrics["elevation_gain_m"]?.value, suffix: "m"))
                if foot {
                    stat("Pace", pace(metrics["average_moving_pace_s_per_km"]?.value))
                } else {
                    stat("Speed", number(metrics["average_moving_speed_mps"]?.value.map { $0 * 3.6 }, suffix: "km/h"))
                }
            }
            ZStack { previewMap }
                .accessibilityElement(children: .ignore)
                .accessibilityLabel(preview == nil ? "Activity map preview unavailable or loading" : preview?.points.isEmpty == true ? "No GPS track" : "Activity route preview")
                .accessibilityIdentifier("activityCardMap")
                .overlay(alignment: .topTrailing) { CardPhotoBadge(activity: activity) }
                .frame(height: 180)
                .clipShape(RoundedRectangle(cornerRadius: 10))
        }
        .padding(.vertical, 8)
        .task(id: model.previewEpoch) {
            preview = nil; loading = true
            let result = await model.preview(activity)
            guard !Task.isCancelled else { return }
            preview = result; loading = false
        }
    }
    private func stat(_ title: String, _ value: String) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(title).font(.caption2).foregroundStyle(.secondary)
            Text(value).font(.caption).fontWeight(.semibold).foregroundStyle(.primary).monospacedDigit()
                .minimumScaleFactor(0.7).lineLimit(1)
        }.frame(maxWidth: .infinity, alignment: .leading)
    }
    @ViewBuilder private var previewMap: some View {
        if let preview, !preview.points.isEmpty {
            Map(initialPosition: .automatic, interactionModes: []) {
                ForEach(Array(sections.enumerated()), id: \.offset) { _, coordinates in
                    MapPolyline(coordinates: coordinates).stroke(.green, lineWidth: 4)
                }
                if let first = preview.points.first, let last = preview.points.last {
                    Annotation("Start", coordinate: .init(latitude: first.latitude, longitude: first.longitude)) {
                        Circle().fill(.green).frame(width: 10, height: 10).overlay(Circle().stroke(.white, lineWidth: 2))
                    }
                    if preview.points.count > 1 {
                        Annotation("Finish", coordinate: .init(latitude: last.latitude, longitude: last.longitude)) {
                            Circle().fill(.red).frame(width: 10, height: 10).overlay(Circle().stroke(.white, lineWidth: 2))
                        }
                    }
                }
            }
            .mapStyle(.standard(elevation: .flat, pointsOfInterest: .excludingAll))
            .allowsHitTesting(false)
            .accessibilityLabel(sections.isEmpty ? "GPS points; no continuous track" : "Activity route preview")
        } else {
            ZStack {
                Color.secondary.opacity(0.12)
                Label(loading ? "Loading map" : preview == nil ? "Map unavailable offline or on this server" : "No GPS track", systemImage: "map")
                    .font(.caption).foregroundStyle(.secondary)
            }.accessibilityIdentifier("activityCardMapUnavailable")
        }
    }
}
