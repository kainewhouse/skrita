import CoreGraphics
import Foundation
import ImageIO
import UniformTypeIdentifiers

/// The three files uploaded for one photo. Derivatives are metadata-free JPEGs.
public struct PhotoUpload: Sendable {
    public let original: Data
    public let display: Data
    public let thumbnail: Data
    /// ISO 8601 with offset, from EXIF DateTimeOriginal + OffsetTimeOriginal only.
    public let capturedAt: String?

    public init(original: Data, display: Data, thumbnail: Data, capturedAt: String?) {
        self.original = original; self.display = display; self.thumbnail = thumbnail; self.capturedAt = capturedAt
    }
}

public enum PhotoProcessingError: Error, LocalizedError, Equatable {
    case unsupportedType, tooLarge, unreadable, metadataRemains

    public var errorDescription: String? {
        switch self {
        case .unsupportedType: return "Only JPEG, HEIC and PNG photos can be added."
        case .tooLarge: return "This photo is larger than 25 MB."
        case .unreadable: return "This photo could not be read."
        case .metadataRemains: return "The photo preview still contained metadata and was not uploaded."
        }
    }
}

/// Derivative creation with ImageIO. Only pixels are carried over: the thumbnail API
/// decodes the image with its orientation applied, the JPEG encoder gets no properties,
/// and every remaining metadata segment is removed before upload. Location metadata is
/// never read. See docs/ARCHITECTURE.md § Activity photos.
public enum PhotoProcessing {
    public static let maxOriginalBytes = 25 * 1024 * 1024
    public static let displayLongEdge = 2048
    public static let thumbnailLongEdge = 400

    /// "image/jpeg", "image/png" or "image/heic" by magic bytes (the server's rule), else nil.
    public static func mediaType(of data: Data) -> String? {
        let bytes = [UInt8](data.prefix(12))
        if bytes.starts(with: [0xFF, 0xD8, 0xFF]) { return "image/jpeg" }
        if bytes.starts(with: [0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A]) { return "image/png" }
        if bytes.count == 12, String(decoding: bytes[4..<8], as: UTF8.self) == "ftyp",
           ["heic", "heix", "heim", "heis", "hevc", "hevx", "mif1", "msf1"].contains(String(decoding: bytes[8..<12], as: UTF8.self)) {
            return "image/heic"
        }
        return nil
    }

    public static func prepare(_ original: Data) throws -> PhotoUpload {
        guard mediaType(of: original) != nil else { throw PhotoProcessingError.unsupportedType }
        guard original.count <= maxOriginalBytes else { throw PhotoProcessingError.tooLarge }
        guard let source = CGImageSourceCreateWithData(original as CFData, [kCGImageSourceShouldCache: false] as CFDictionary),
              CGImageSourceGetCount(source) > 0 else { throw PhotoProcessingError.unreadable }
        return PhotoUpload(original: original,
                           display: try derivative(source, longEdge: displayLongEdge),
                           thumbnail: try derivative(source, longEdge: thumbnailLongEdge),
                           capturedAt: capturedAt(source))
    }

    static func derivative(_ source: CGImageSource, longEdge: Int) throws -> Data {
        let options: [CFString: Any] = [
            kCGImageSourceCreateThumbnailFromImageAlways: true,
            kCGImageSourceCreateThumbnailWithTransform: true,
            kCGImageSourceThumbnailMaxPixelSize: longEdge,
            kCGImageSourceShouldCacheImmediately: true,
        ]
        guard let image = CGImageSourceCreateThumbnailAtIndex(source, 0, options as CFDictionary) else {
            throw PhotoProcessingError.unreadable
        }
        return try jpeg(image)
    }

    /// Encode pixels as JPEG with no properties, then strip any metadata the encoder added.
    public static func jpeg(_ image: CGImage, quality: Double = 0.85) throws -> Data {
        let output = NSMutableData()
        guard let destination = CGImageDestinationCreateWithData(output, UTType.jpeg.identifier as CFString, 1, nil) else {
            throw PhotoProcessingError.unreadable
        }
        CGImageDestinationAddImage(destination, image, [kCGImageDestinationLossyCompressionQuality: quality] as CFDictionary)
        guard CGImageDestinationFinalize(destination) else { throw PhotoProcessingError.unreadable }
        guard let stripped = JPEGMetadata.strip(output as Data), JPEGMetadata.isClean(stripped) else {
            throw PhotoProcessingError.metadataRemains
        }
        return stripped
    }

    /// Capture time from EXIF DateTimeOriginal with OffsetTimeOriginal; nil without an offset.
    static func capturedAt(_ source: CGImageSource) -> String? {
        guard let properties = CGImageSourceCopyPropertiesAtIndex(source, 0, nil) as? [CFString: Any],
              let exif = properties[kCGImagePropertyExifDictionary] as? [CFString: Any],
              let original = exif[kCGImagePropertyExifDateTimeOriginal] as? String,
              let offset = exif[kCGImagePropertyExifOffsetTimeOriginal] as? String else { return nil }
        let parts = original.split(separator: " ")
        guard parts.count == 2, offset.range(of: #"^[+-]\d{2}:\d{2}$"#, options: .regularExpression) != nil else { return nil }
        let text = parts[0].replacingOccurrences(of: ":", with: "-") + "T" + parts[1] + offset
        return APIJSON.date(text) == nil ? nil : text
    }
}

/// JPEG segment filter matching the server's derivative rule: keep APP0 JFIF/JFXX,
/// APP2 ICC_PROFILE, APP14 Adobe, frame/table/scan segments and EOI; drop every other
/// APPn (EXIF, XMP, MPF, IPTC, maker data), comments and anything after EOI.
public enum JPEGMetadata {
    private static let standalone: Set<UInt8> = Set([0x01] + Array(0xD0...0xD7))

    /// Allowed (true) or metadata (false) for a segment marker and its payload.
    private static func allowed(_ marker: UInt8, _ payload: ArraySlice<UInt8>) -> Bool {
        func starts(_ prefix: String) -> Bool { payload.starts(with: Array(prefix.utf8)) }
        switch marker {
        case 0xE0: return starts("JFIF\0") || starts("JFXX\0")
        case 0xE2: return starts("ICC_PROFILE\0")
        case 0xEE: return starts("Adobe")
        case 0xE1, 0xE3...0xED, 0xEF, 0xFE: return false
        default: return true
        }
    }

    /// Visit segments; returns false for a malformed stream. `visit(marker, segmentRange,
    /// payloadRange)` covers the marker bytes through the payload; scan data follows SOS.
    private static func walk(_ bytes: [UInt8], _ visit: (UInt8, Range<Int>, Range<Int>, Range<Int>?) -> Void) -> Bool {
        guard bytes.count >= 4, bytes[0] == 0xFF, bytes[1] == 0xD8 else { return false }
        var position = 2
        while true {
            guard position < bytes.count, bytes[position] == 0xFF else { return false }
            let markerStart = position
            while position < bytes.count && bytes[position] == 0xFF { position += 1 }
            guard position < bytes.count else { return false }
            let marker = bytes[position]
            position += 1
            if marker == 0xD9 {
                visit(marker, markerStart..<position, position..<position, nil)
                return true
            }
            guard !standalone.contains(marker), marker != 0xD8, position + 2 <= bytes.count else { return false }
            let length = Int(bytes[position]) << 8 | Int(bytes[position + 1])
            guard length >= 2, position + length <= bytes.count else { return false }
            let end = position + length
            var scan: Range<Int>?
            if marker == 0xDA {
                var index = end
                while true {
                    guard let next = bytes[index...].firstIndex(of: 0xFF), next + 1 < bytes.count else { return false }
                    let following = bytes[next + 1]
                    if following == 0x00 || (0xD0...0xD7).contains(following) { index = next + 2; continue }
                    scan = end..<next
                    break
                }
            }
            visit(marker, markerStart..<end, (position + 2)..<end, scan)
            position = scan?.upperBound ?? end
        }
    }

    /// The JPEG without metadata segments, or nil if it is not a well-formed JPEG.
    public static func strip(_ data: Data) -> Data? {
        let bytes = [UInt8](data)
        var output: [UInt8] = [0xFF, 0xD8]
        let ok = walk(bytes) { marker, segment, payload, scan in
            guard allowed(marker, bytes[payload]) else { return }
            output += [0xFF, marker]
            // Length field and payload; EOI has neither. Fill bytes are not copied.
            if marker != 0xD9 { output += bytes[(payload.lowerBound - 2)..<payload.upperBound] }
            if let scan { output += bytes[scan] }
        }
        return ok ? Data(output) : nil
    }

    /// True when the JPEG is well-formed and has no metadata segments (the server's rule).
    public static func isClean(_ data: Data) -> Bool {
        let bytes = [UInt8](data)
        var clean = true
        var end = 0
        let ok = walk(bytes) { marker, segment, payload, scan in
            if !allowed(marker, bytes[payload]) { clean = false }
            end = scan?.upperBound ?? segment.upperBound
        }
        return ok && clean && end == bytes.count
    }
}
