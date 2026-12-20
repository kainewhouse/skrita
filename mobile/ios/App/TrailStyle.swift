import SwiftUI

extension Color {
    static let trailMint = Color(red: 0.43, green: 1, blue: 0.76)
    static let trailPine = Color(red: 0.015, green: 0.28, blue: 0.22)
    static let trailAccent = Color(uiColor: UIColor { traits in
        traits.userInterfaceStyle == .dark
            ? UIColor(red: 0.37, green: 0.94, blue: 0.70, alpha: 1)
            : UIColor(red: 0.0, green: 0.42, blue: 0.30, alpha: 1)
    })
}

struct SportBadge: View {
    let sport: String
    private var symbol: String {
        switch sport {
        case "running", "trail_running", "indoor_running": return "figure.run"
        case "cycling", "indoor_cycling", "e_cycling", "mountain_biking", "gravel_cycling", "road_biking": return "bicycle"
        case "walking": return "figure.walk"
        case "hiking", "snowshoeing": return "figure.hiking"
        case "backcountry_skiing": return "figure.skiing.crosscountry"
        case "alpine_skiing", "resort_skiing": return "figure.skiing.downhill"
        case "cross_country_skiing", "skate_skiing": return "figure.skiing.crosscountry"
        case "snowboarding": return "figure.snowboarding"
        case "rowing", "indoor_rowing": return "figure.rower"
        case "strength_training": return "figure.strengthtraining.traditional"
        case "swimming", "lap_swimming", "open_water_swimming": return "figure.pool.swim"
        default: return "figure.mixed.cardio"
        }
    }
    var body: some View {
        Image(systemName: symbol).font(.title3.weight(.semibold))
            .foregroundStyle(sportColor(sport)).frame(width: 42, height: 42)
            .background(sportColor(sport).opacity(0.13), in: Circle()).accessibilityHidden(true)
    }
}

/// A decorative contour pattern. No recorded positions are used.
struct ContourBackground: View {
    var body: some View {
        LinearGradient(colors: [Color(red: 0.02, green: 0.14, blue: 0.13), .trailPine],
                       startPoint: .bottomLeading, endPoint: .topTrailing)
            .overlay {
                Canvas { context, size in
                    for i in 0..<18 {
                        let d = CGFloat(i) * 9
                        var path = Path()
                        path.move(to: CGPoint(x: size.width * 0.28 + d, y: -1))
                        path.addCurve(to: CGPoint(x: size.width * 0.79 + d, y: -2),
                                      control1: CGPoint(x: size.width * 0.88 - d, y: 38 + d),
                                      control2: CGPoint(x: size.width * 0.53 + d, y: 210 - d))
                        context.stroke(path, with: .color(Color.trailMint.opacity(0.13)), lineWidth: 0.8)
                    }
                }.allowsHitTesting(false).accessibilityHidden(true)
            }
    }
}
