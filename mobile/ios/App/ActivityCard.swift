import SwiftUI
import MapKit
import SkritaCore

struct ActivityCard: View {
    @EnvironmentObject private var model: LibraryModel
    let activity: ActivitySummary
    var compact = false
    @State private var preview: ActivityPreview?
    @State private var loading = true
    @Environment(\.dynamicTypeSize) private var dynamicType

    private var metrics: [String: Metric] { activity.analysis?.metrics ?? [:] }
    private var profile: SportDisplay { SportDisplay(activity.presentationSport) }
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
        VStack(alignment: .leading, spacing: 14) {
            HStack(spacing: 10) {
                SportBadge(sport: activity.presentationSport)
                VStack(alignment: .leading, spacing: 4) {
                    Text(model.displayName(for: activity)).font(.title3.bold()).foregroundStyle(.primary)
                        .lineLimit(3).fixedSize(horizontal: false, vertical: true)
                    Text("\(sportName(activity.presentationSport)) · \(activity.startDate?.formatted(date: .abbreviated, time: .shortened) ?? "Date unavailable")")
                        .font(.caption).foregroundStyle(.secondary)
                }
                Spacer(minLength: 0)
                if compact, model.photoInfo(activity).count > 0 {
                    let count = model.photoInfo(activity).count
                    Label("\(count)", systemImage: "photo.on.rectangle")
                        .font(.caption).foregroundStyle(.secondary)
                        .accessibilityLabel(count == 1 ? "1 photo" : "\(count) photos")
                        .accessibilityIdentifier("activityCardPhotos")
                }
                if let records = activity.prCount, records > 0, activity.analysis != nil {
                    HStack(spacing: 5) {
                        Image(systemName: "trophy.fill")
                        Text("\(records)")
                    }.fixedSize().font(.caption.bold()).foregroundStyle(.orange)
                        .padding(.horizontal, 8).padding(.vertical, 5)
                        .background(.orange.opacity(0.14), in: Capsule())
                        .accessibilityElement(children: .ignore)
                        .accessibilityLabel(records == 1 ? "1 current library record" : "\(records) current library records")
                        .accessibilityIdentifier("activityCardPRs")
                }
            }.padding(.horizontal, 15)
            LazyVGrid(columns: Array(repeating: GridItem(.flexible(), alignment: .leading),
                                     count: dynamicType.isAccessibilitySize ? 2 : 4), alignment: .leading, spacing: 10) {
                stat("Distance", distance(metrics["distance_m"]?.value))
                stat("Moving", duration(metrics["moving_time_s"]?.value))
                if profile.downhill {
                    stat("Descent", elevation(metrics["elevation_loss_m"]?.value))
                } else if let gain = metrics["elevation_gain_m"]?.value {
                    stat(activity.presentationSport == "backcountry_skiing" ? "Climbed" : "Elevation", elevation(gain))
                } else {
                    stat("Heart rate", number(metrics["average_heart_rate_bpm"]?.value, suffix: "bpm"))
                }
                if profile.usesPace {
                    stat("Pace", pace(metrics["average_moving_pace_s_per_km"]?.value))
                } else {
                    stat("Speed", speed(metrics["average_moving_speed_mps"]?.value))
                }
            }.padding(.horizontal, 15)
            if !compact {
                ZStack { previewMap }
                    .accessibilityElement(children: .ignore)
                    .accessibilityLabel(preview == nil ? "Activity map preview unavailable or loading" : preview?.points.isEmpty == true ? "No GPS track" : "Activity route preview")
                    .accessibilityIdentifier("activityCardMap")
                    .overlay(alignment: .topTrailing) { CardPhotoBadge(activity: activity) }
                    .frame(height: 208)
                    .clipped()
            }
        }
        .padding(.top, 16)
        .padding(.bottom, compact ? 16 : 0)
        .task(id: "\(model.previewEpoch)|\(compact)") {
            guard !compact else { preview = nil; return }
            preview = nil; loading = true
            let result = await model.preview(activity)
            guard !Task.isCancelled else { return }
            preview = result; loading = false
        }
    }
    private func stat(_ title: String, _ value: String) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(title).font(.caption).foregroundStyle(.secondary)
            Text(value).font(.system(.headline, design: .rounded, weight: .bold)).foregroundStyle(.primary).monospacedDigit()
                .minimumScaleFactor(0.7).lineLimit(1)
        }.frame(maxWidth: .infinity, alignment: .leading)
    }
    @ViewBuilder private var previewMap: some View {
        if let preview, !preview.points.isEmpty {
            RouteMap(points: preview.points.map { .init(latitude: $0.latitude, longitude: $0.longitude) },
                     sections: sections, preview: true, aerial: .constant(false))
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
