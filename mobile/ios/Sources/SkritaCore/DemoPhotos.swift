import CoreGraphics
import Foundation

/// Fictional demo photos drawn programmatically (gradient sky, ridgeline, sun, trail).
/// No photographs, downloads or personal images are bundled.
public enum DemoPhotos {
    public static let count = 3

    public static func photos(activityId: String) -> [ActivityPhoto] {
        (0..<count).map { index in
            let display = PhotoVariant(sha256: "demo-\(index)-display", mediaType: "image/jpeg", byteCount: 0, width: 1600, height: 1200)
            let thumbnail = PhotoVariant(sha256: "demo-\(index)-thumbnail", mediaType: "image/jpeg", byteCount: 0, width: 400, height: 300)
            return ActivityPhoto(id: "demo-photo-\(index + 1)", activityId: activityId, position: index, cover: index == 0,
                                 capturedAt: nil, createdAt: "2026-01-05T16:00:00+00:00", width: 1600, height: 1200,
                                 original: display, display: display, thumbnail: thumbnail)
        }
    }

    /// Metadata-free JPEG of demo photo `index` at the given variant's size.
    public static func jpeg(index: Int, variant: PhotoImageVariant) throws -> Data {
        let (width, height) = variant == .thumbnail ? (400, 300) : (1600, 1200)
        guard let image = image(index: index, width: width, height: height) else { throw PhotoProcessingError.unreadable }
        return try PhotoProcessing.jpeg(image)
    }

    public static func image(index: Int, width: Int, height: Int) -> CGImage? {
        guard let context = CGContext(data: nil, width: width, height: height, bitsPerComponent: 8, bytesPerRow: 0,
                                      space: CGColorSpace(name: CGColorSpace.sRGB)!,
                                      bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue) else { return nil }
        let w = CGFloat(width), h = CGFloat(height)
        let palettes: [[CGFloat]] = [
            [0.98, 0.72, 0.45, 0.35, 0.55, 0.80],  // dawn
            [0.55, 0.78, 0.95, 0.20, 0.45, 0.80],  // midday
            [0.95, 0.45, 0.40, 0.25, 0.20, 0.45],  // dusk
        ]
        let p = palettes[index % palettes.count]
        let sky = CGGradient(colorsSpace: CGColorSpace(name: CGColorSpace.sRGB),
                             colors: [CGColor(srgbRed: p[0], green: p[1], blue: p[2], alpha: 1),
                                      CGColor(srgbRed: p[3], green: p[4], blue: p[5], alpha: 1)] as CFArray,
                             locations: [0, 1])!
        context.drawLinearGradient(sky, start: CGPoint(x: 0, y: 0), end: CGPoint(x: 0, y: h), options: [])
        context.setFillColor(CGColor(srgbRed: 1, green: 0.95, blue: 0.8, alpha: 0.9))
        let sun = CGFloat(index + 1) / 4
        context.fillEllipse(in: CGRect(x: w * sun, y: h * 0.62, width: w * 0.12, height: w * 0.12))
        for (layer, shade) in [(0, 0.32), (1, 0.18)] {
            context.setFillColor(CGColor(srgbRed: 0.05, green: shade, blue: 0.12, alpha: 1))
            context.move(to: CGPoint(x: 0, y: 0))
            let peaks = 5 + index + layer
            for step in 0...peaks {
                let x = w * CGFloat(step) / CGFloat(peaks)
                let rise = (step + index + layer).isMultiple(of: 2) ? 0.55 : 0.32
                context.addLine(to: CGPoint(x: x, y: h * CGFloat(rise - 0.12 * Double(layer))))
            }
            context.addLine(to: CGPoint(x: w, y: 0))
            context.closePath()
            context.fillPath()
        }
        context.setStrokeColor(CGColor(srgbRed: 0.55, green: 0.95, blue: 0.7, alpha: 1))
        context.setLineWidth(max(2, w / 160))
        context.move(to: CGPoint(x: w * 0.1, y: h * 0.05))
        context.addCurve(to: CGPoint(x: w * 0.9, y: h * 0.25), control1: CGPoint(x: w * 0.5, y: h * 0.02),
                         control2: CGPoint(x: w * 0.4, y: h * 0.3))
        context.strokePath()
        return context.makeImage()
    }
}
