import SwiftUI
import MapKit

/// Shared presentation for a passive feed preview and a pannable detail map.
/// Keep the camera local so loading photos and moving the chart cursor never reset it.
struct RouteMap: View {
    let points: [CLLocationCoordinate2D]
    let sections: [[CLLocationCoordinate2D]]
    var cursor: CLLocationCoordinate2D? = nil
    var preview = false
    var open: (() -> Void)? = nil
    @Binding var aerial: Bool
    @State private var camera: MapCameraPosition = .automatic
    @Environment(\.colorScheme) private var scheme

    private var framed: MapCameraPosition {
        guard let first = points.first else { return .automatic }
        var bounds = MKMapRect(origin: MKMapPoint(first), size: .init(width: 0, height: 0))
        for coordinate in points.dropFirst() {
            bounds = bounds.union(MKMapRect(origin: MKMapPoint(coordinate), size: .init(width: 0, height: 0)))
        }
        let minimum = 110 * MKMapPointsPerMeterAtLatitude(first.latitude)
        return .rect(bounds.insetBy(dx: -max(minimum, bounds.width * 0.15),
                                    dy: -max(minimum, bounds.height * 0.18)))
    }

    private var bright: Bool { aerial || scheme == .dark }
    private var ink: Color { bright ? .trailMint : Color(red: 0, green: 0.48, blue: 0.32) }
    private var style: MapStyle {
        aerial ? .hybrid(elevation: .realistic, pointsOfInterest: .excludingAll)
            : .standard(elevation: .realistic, emphasis: .muted, pointsOfInterest: .excludingAll)
    }

    var body: some View {
        Map(position: $camera, interactionModes: preview ? [] : [.pan, .zoom, .rotate, .pitch]) {
            ForEach(sections.indices, id: \.self) { index in
                MapPolyline(coordinates: sections[index])
                    .stroke(bright ? Color.black.opacity(0.7) : Color.white.opacity(0.94),
                            style: StrokeStyle(lineWidth: preview ? 7 : 8, lineCap: .round, lineJoin: .round))
            }
            ForEach(sections.indices, id: \.self) { index in
                MapPolyline(coordinates: sections[index])
                    .stroke(ink, style: StrokeStyle(lineWidth: preview ? 3.8 : 4.8, lineCap: .round, lineJoin: .round))
            }
            if let start = points.first, let end = points.last {
                let loop = MKMapPoint(start).distance(to: MKMapPoint(end)) < 25
                if !loop || points.count == 1 {
                    Annotation("Start", coordinate: start) { pin("play.fill", color: .trailPine) }
                        .annotationTitles(.hidden)
                }
                if points.count > 1 {
                    Annotation(loop ? "Start and finish" : "Finish", coordinate: end) {
                        pin("flag.checkered", color: loop ? .trailPine : Color(red: 0.84, green: 0.26, blue: 0.12))
                    }.annotationTitles(.hidden)
                }
            }
            if let cursor {
                Annotation("Selected distance", coordinate: cursor) {
                    Circle().fill(Color.blue).frame(width: 17, height: 17).overlay(Circle().stroke(.white, lineWidth: 3)).shadow(radius: 2)
                }
            }
        }
        .mapStyle(style)
        .mapControls { if !preview { MapCompass() } }
        .onAppear { camera = framed }
        .simultaneousGesture(TapGesture().onEnded { open?() })
        .allowsHitTesting(!preview)
        .overlay(alignment: .topLeading) {
            if !preview {
                VStack(spacing: 1) {
                    Button { aerial.toggle() } label: {
                        Image(systemName: aerial ? "map" : "globe.americas.fill").frame(width: 44, height: 44)
                    }.accessibilityLabel(aerial ? "Show standard map" : "Show satellite map")
                    Divider().frame(width: 30)
                    Button { camera = framed } label: {
                        Image(systemName: "scope").frame(width: 44, height: 44)
                    }.accessibilityLabel("Fit entire route")
                }
                .font(.body.weight(.semibold)).foregroundStyle(.primary).buttonStyle(.plain)
                .background(.regularMaterial, in: RoundedRectangle(cornerRadius: 16))
                .shadow(color: .black.opacity(0.13), radius: 5, y: 2).padding(12)
            }
        }
    }

    private func pin(_ symbol: String, color: Color) -> some View {
        Image(systemName: symbol).font(.system(size: preview ? 9 : 12, weight: .bold))
            .foregroundStyle(.white).frame(width: preview ? 19 : 25, height: preview ? 19 : 25)
            .background(color, in: Circle()).overlay(Circle().stroke(.white, lineWidth: 2))
            .shadow(color: .black.opacity(0.3), radius: 2, y: 1)
    }
}
