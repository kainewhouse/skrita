import CoreGraphics
import Foundation
import ImageIO
import UniformTypeIdentifiers
import XCTest
@testable import SkritaCore

/// Scripted responses per request; records what was sent.
private actor ScriptedTransport: HTTPTransport {
    var script: [(Int, Data)?]
    var requests: [URLRequest] = []
    init(_ script: [(Int, Data)?]) { self.script = script }
    func sent() -> [URLRequest] { requests }

    func send(_ request: URLRequest) async throws -> (Data, HTTPURLResponse) {
        requests.append(request)
        let next = script.isEmpty ? (500, Data()) : script.removeFirst()
        guard let (code, body) = next else { throw URLError(.networkConnectionLost) }
        return (body, HTTPURLResponse(url: request.url!, statusCode: code, httpVersion: nil, headerFields: nil)!)
    }
}

final class PhotoTests: XCTestCase {
    private func resource(_ name: String) throws -> Data {
        try Data(contentsOf: XCTUnwrap(Bundle.module.url(forResource: name, withExtension: "json")))
    }

    /// A synthetic "camera original" JPEG with EXIF GPS, a capture time and orientation 6.
    private func cameraOriginal(width: Int = 3000, height: Int = 2000) throws -> Data {
        let image = try XCTUnwrap(DemoPhotos.image(index: 1, width: width, height: height))
        let output = NSMutableData()
        let destination = try XCTUnwrap(CGImageDestinationCreateWithData(output, UTType.jpeg.identifier as CFString, 1, nil))
        let properties: [CFString: Any] = [
            kCGImagePropertyOrientation: 6,
            kCGImagePropertyGPSDictionary: [
                kCGImagePropertyGPSLatitude: 12.5, kCGImagePropertyGPSLatitudeRef: "N",
                kCGImagePropertyGPSLongitude: 45.25, kCGImagePropertyGPSLongitudeRef: "E",
            ],
            kCGImagePropertyExifDictionary: [
                kCGImagePropertyExifDateTimeOriginal: "2026:01:05 08:15:30",
                kCGImagePropertyExifOffsetTimeOriginal: "-07:00",
            ],
            kCGImagePropertyTIFFDictionary: [kCGImagePropertyTIFFMake: "Synthetic", kCGImagePropertyTIFFModel: "Test"],
        ]
        CGImageDestinationAddImage(destination, image, properties as CFDictionary)
        XCTAssertTrue(CGImageDestinationFinalize(destination))
        return output as Data
    }

    private func properties(_ data: Data) throws -> [CFString: Any] {
        let source = try XCTUnwrap(CGImageSourceCreateWithData(data as CFData, nil))
        return try XCTUnwrap(CGImageSourceCopyPropertiesAtIndex(source, 0, nil) as? [CFString: Any])
    }

    func testContractFixturesDecode() throws {
        let list = try APIJSON.decoder().decode(ActivityPhotoList.self, from: resource("photos-contract"))
        XCTAssertEqual(list.photos.count, 2)
        XCTAssertTrue(list.photos[0].cover)
        XCTAssertEqual(list.photos[0].thumbnail?.width, 400)
        XCTAssertEqual(list.photos[0].capturedAt, "2026-01-01T13:05:00+00:00")
        XCTAssertNil(list.photos[1].display)
        XCTAssertEqual(list.limits?.displayLongEdge, 2048)
        let page = try APIJSON.decoder().decode(ActivitySearchPage.self, from: resource("search-contract"))
        XCTAssertEqual(page.items.first?.photoCount, 0)
        XCTAssertTrue(try APIJSON.demo().library.capabilities.features.contains("activity_photos"))
    }

    func testDerivativesCarryPixelsOnly() throws {
        let original = try cameraOriginal()
        XCTAssertNotNil(try properties(original)[kCGImagePropertyGPSDictionary], "fixture must contain GPS")
        let upload = try PhotoProcessing.prepare(original)
        XCTAssertEqual(upload.original, original, "the original is uploaded unchanged")
        XCTAssertEqual(upload.capturedAt, "2026-01-05T08:15:30-07:00")
        for (data, edge) in [(upload.display, 2048), (upload.thumbnail, 400)] {
            XCTAssertTrue(JPEGMetadata.isClean(data))
            XCTAssertNil(data.range(of: Data("Exif".utf8)))
            let props = try properties(data)
            XCTAssertNil(props[kCGImagePropertyGPSDictionary])
            XCTAssertNil(props[kCGImagePropertyTIFFDictionary])
            XCTAssertNil((props[kCGImagePropertyExifDictionary] as? [CFString: Any])?[kCGImagePropertyExifDateTimeOriginal])
            let width = try XCTUnwrap(props[kCGImagePropertyPixelWidth] as? Int)
            let height = try XCTUnwrap(props[kCGImagePropertyPixelHeight] as? Int)
            // Orientation 6 is applied to the pixels: landscape 3000x2000 becomes portrait.
            XCTAssertEqual(max(width, height), edge)
            XCTAssertGreaterThan(height, width)
            XCTAssertNil(props[kCGImagePropertyOrientation].flatMap { ($0 as? Int) == 1 ? nil : $0 })
        }
    }

    func testStripRemovesEveryMetadataSegment() throws {
        func segment(_ marker: UInt8, _ payload: [UInt8]) -> [UInt8] {
            [0xFF, marker, UInt8((payload.count + 2) >> 8), UInt8((payload.count + 2) & 0xFF)] + payload
        }
        let frame = segment(0xC0, [8, 0, 10, 0, 20, 1, 1, 0x11, 0])
        let scan = segment(0xDA, [1, 1, 0, 0, 0x3F, 0]) + [0x12, 0xFF, 0x00, 0x34, 0xFF, 0xD0]
        let jfif = segment(0xE0, Array("JFIF\0".utf8) + [1, 1, 0, 0, 1, 0, 1, 0, 0])
        let dirty: [UInt8] = [0xFF, 0xD8] + jfif + segment(0xE1, Array("Exif\0\0GPS".utf8))
            + segment(0xE1, Array("http://ns.adobe.com/xap/1.0/\0".utf8)) + segment(0xE2, Array("MPF\0".utf8))
            + segment(0xED, Array("Photoshop 3.0\0".utf8)) + segment(0xFE, Array("note".utf8))
            + segment(0xE2, Array("ICC_PROFILE\0".utf8) + [1, 1]) + frame + scan + [0xFF, 0xD9] + Array("trailer".utf8)
        XCTAssertFalse(JPEGMetadata.isClean(Data(dirty)))
        let stripped = try XCTUnwrap(JPEGMetadata.strip(Data(dirty)))
        XCTAssertTrue(JPEGMetadata.isClean(stripped))
        let expected: [UInt8] = [0xFF, 0xD8] + jfif + segment(0xE2, Array("ICC_PROFILE\0".utf8) + [1, 1]) + frame + scan + [0xFF, 0xD9]
        XCTAssertEqual([UInt8](stripped), expected)
        XCTAssertNil(JPEGMetadata.strip(Data([0xFF, 0xD8, 0xFF, 0xC0, 0x00])))
        XCTAssertEqual(PhotoProcessing.mediaType(of: Data([0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A, 0, 0, 0, 0])), "image/png")
        XCTAssertEqual(PhotoProcessing.mediaType(of: Data([0, 0, 0, 24]) + Data("ftypheic".utf8)), "image/heic")
        XCTAssertNil(PhotoProcessing.mediaType(of: Data("GIF89a......".utf8)))
        XCTAssertThrowsError(try PhotoProcessing.prepare(Data("GIF89a......".utf8)))
        for index in 0..<DemoPhotos.count {
            XCTAssertTrue(JPEGMetadata.isClean(try DemoPhotos.jpeg(index: index, variant: .thumbnail)))
        }
    }

    func testUploadRetriesNetworkFailuresButNotRejections() async throws {
        let list = try APIJSON.decoder().decode(ActivityPhotoList.self, from: resource("photos-contract"))
        let encoder = JSONEncoder()
        encoder.keyEncodingStrategy = .convertToSnakeCase
        let bare = list.photos[1]
        let upload = PhotoUpload(original: Data([0xFF, 0xD8, 0xFF, 1]), display: Data([1]), thumbnail: Data([2]), capturedAt: "2026-01-05T08:15:30-07:00")
        let transport = ScriptedTransport([nil, (201, try encoder.encode(bare)), nil, (200, try encoder.encode(bare)), (200, try encoder.encode(list.photos[0]))])
        let client = try APIClient(endpoint: "https://library.example", token: String(repeating: "t", count: 40), transport: transport)
        let photo = try await client.uploadPhoto(upload, to: bare.activityId, retryDelay: .milliseconds(1))
        XCTAssertEqual(photo.id, list.photos[0].id)
        let requests = await transport.sent()
        XCTAssertEqual(requests.map { $0.httpMethod ?? "" }, ["POST", "POST", "PUT", "PUT", "PUT"])
        XCTAssertTrue(requests[0].url!.absoluteString.contains("captured_at=2026-01-05T08:15:30-07:00"))
        XCTAssertTrue(requests[2].url!.path.hasSuffix("/display"))
        XCTAssertTrue(requests[4].url!.path.hasSuffix("/thumbnail"))
        XCTAssertTrue(requests.allSatisfy { $0.value(forHTTPHeaderField: "X-Skrita-Client") == "local" })

        let rejecting = ScriptedTransport([(422, Data(#"{"detail":"Unsupported image type"}"#.utf8))])
        let other = try APIClient(endpoint: "https://library.example", token: String(repeating: "t", count: 40), transport: rejecting)
        do {
            _ = try await other.uploadPhoto(upload, to: bare.activityId, retryDelay: .milliseconds(1))
            XCTFail("expected rejection")
        } catch {
            XCTAssertEqual(error as? PhotoUploadError, .rejected("Unsupported image type"))
        }
        let rejectedCount = await rejecting.sent().count
        XCTAssertEqual(rejectedCount, 1)
    }

    func testUploadStopsWhenConnectionChangesBetweenRequests() async throws {
        let list = try APIJSON.decoder().decode(ActivityPhotoList.self, from: resource("photos-contract"))
        let encoder = JSONEncoder()
        encoder.keyEncodingStrategy = .convertToSnakeCase
        let bare = list.photos[1]
        let transport = ScriptedTransport([(201, try encoder.encode(bare))])
        let client = try APIClient(endpoint: "https://library.example", token: String(repeating: "t", count: 40), transport: transport)
        let upload = PhotoUpload(original: Data([1]), display: Data([2]), thumbnail: Data([3]), capturedAt: nil)
        var checks = 0
        do {
            _ = try await client.uploadPhoto(upload, to: bare.activityId) {
                checks += 1
                if checks == 2 { throw APIError.cancelled }
            }
            XCTFail("expected connection cancellation")
        } catch APIError.cancelled {}
        let requests = await transport.sent()
        XCTAssertEqual(requests.count, 1)
        XCTAssertEqual(requests.first?.httpMethod, "POST")
    }

    func testCancelledUploadDoesNotRetry() async throws {
        let transport = ScriptedTransport([nil, nil])
        let client = try APIClient(endpoint: "https://library.example", token: String(repeating: "t", count: 40), transport: transport)
        let upload = PhotoUpload(original: Data([1]), display: Data([2]), thumbnail: Data([3]), capturedAt: nil)
        let task = Task { try await client.uploadPhoto(upload, to: "activity", retryDelay: .seconds(30)) }
        while await transport.sent().isEmpty { await Task.yield() }
        task.cancel()
        do {
            _ = try await task.value
            XCTFail("expected cancellation")
        } catch is CancellationError {}
        let requests = await transport.sent()
        XCTAssertEqual(requests.count, 1)
    }

    func testLivePhotoRoundTrip() async throws {
        guard let endpoint = ProcessInfo.processInfo.environment["SKRITA_TEST_URL"] else {
            throw XCTSkip("Set SKRITA_TEST_URL to an isolated synthetic backend for the live contract test")
        }
        let client = try APIClient(endpoint: endpoint, token: "", allowSimulatorHTTP: true)
        let snapshot = try await client.fetchSnapshot()
        XCTAssertTrue(snapshot.library.capabilities.features.contains("activity_photos"))
        let activity = try XCTUnwrap(snapshot.library.activities.last)
        let original = try cameraOriginal(width: 1200, height: 800)
        let upload = try PhotoProcessing.prepare(original)
        let photo = try await client.uploadPhoto(upload, to: activity.id)
        do {
            XCTAssertNotNil(photo.display)
            XCTAssertEqual(photo.thumbnail?.height, 400)
            XCTAssertEqual(photo.capturedAt, "2026-01-05T15:15:30+00:00")
            let list = try await client.photos(activity.id)
            XCTAssertEqual(list.photos.map(\.id), [photo.id])
            let thumbnail = try await client.photoImage(activity.id, photoId: photo.id, variant: .thumbnail)
            XCTAssertTrue(JPEGMetadata.isClean(thumbnail))
            XCTAssertNil(try properties(thumbnail)[kCGImagePropertyGPSDictionary])
            let stored = try await client.photoImage(activity.id, photoId: photo.id, variant: .original)
            XCTAssertEqual(stored, original)
            // Server-side rule: a derivative with EXIF is rejected even if a client sends one.
            do {
                _ = try await client.uploadPhoto(PhotoUpload(original: original, display: original, thumbnail: upload.thumbnail, capturedAt: nil), to: activity.id)
                XCTFail("EXIF derivative accepted")
            } catch let PhotoUploadError.rejected(reason) {
                XCTAssertTrue(reason.contains("metadata"))
            }
            let refreshed = try await client.fetchSnapshot()
            XCTAssertEqual(refreshed.library.activities.first { $0.id == activity.id }?.photoCount, 1)
        }
        try await client.deletePhoto(activity.id, photoId: photo.id)
        let empty = try await client.photos(activity.id)
        XCTAssertTrue(empty.photos.isEmpty)
    }
}
