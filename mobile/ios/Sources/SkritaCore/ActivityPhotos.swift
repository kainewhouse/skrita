import CryptoKit
import Foundation

/// One stored file of a photo (original, display or thumbnail).
public struct PhotoVariant: Codable, Sendable, Hashable {
    public let sha256: String
    public let mediaType: String
    public let byteCount: Int
    public let width: Int?
    public let height: Int?

    public init(sha256: String, mediaType: String, byteCount: Int, width: Int?, height: Int?) {
        self.sha256 = sha256; self.mediaType = mediaType; self.byteCount = byteCount
        self.width = width; self.height = height
    }
}

/// A photo attached to an activity. Lists never carry the original's metadata.
public struct ActivityPhoto: Codable, Identifiable, Sendable, Hashable {
    public let id: String
    public let activityId: String
    public let position: Int
    public let cover: Bool
    public let capturedAt: String?
    public let createdAt: String
    public let width: Int?
    public let height: Int?
    public let original: PhotoVariant
    public let display: PhotoVariant?
    public let thumbnail: PhotoVariant?

    public init(id: String, activityId: String, position: Int, cover: Bool, capturedAt: String?, createdAt: String,
                width: Int?, height: Int?, original: PhotoVariant, display: PhotoVariant?, thumbnail: PhotoVariant?) {
        self.id = id; self.activityId = activityId; self.position = position; self.cover = cover
        self.capturedAt = capturedAt; self.createdAt = createdAt; self.width = width; self.height = height
        self.original = original; self.display = display; self.thumbnail = thumbnail
    }
}

public struct PhotoLimits: Codable, Sendable {
    public let originalBytes: Int
    public let displayBytes: Int
    public let displayLongEdge: Int
    public let thumbnailBytes: Int
    public let thumbnailLongEdge: Int
    public let photosPerActivity: Int
}

public struct ActivityPhotoList: Codable, Sendable {
    public let activityId: String
    public let photos: [ActivityPhoto]
    public let limits: PhotoLimits?
}

public enum PhotoImageVariant: String, Sendable { case thumbnail, display, original }

/// Upload failures with the server's reason where it gave one.
public enum PhotoUploadError: Error, LocalizedError, Equatable {
    case rejected(String)

    public var errorDescription: String? {
        switch self { case .rejected(let reason): return reason }
    }
}

extension APIClient {
    /// Ordered photos of an activity. Requires capability `activity_photos`.
    public func photos(_ activityId: String) async throws -> ActivityPhotoList {
        try await get("api/activities/\(activityId)/photos")
    }

    /// Image bytes of one variant. Thumbnails and display images are metadata-free JPEGs.
    public func photoImage(_ activityId: String, photoId: String, variant: PhotoImageVariant) async throws -> Data {
        let (data, response) = try await send("GET", "api/activities/\(activityId)/photos/\(photoId)/\(variant.rawValue)", accept: "image/*")
        guard response.statusCode == 200 else { throw APIError.http(response.statusCode) }
        guard data.count <= PhotoProcessing.maxOriginalBytes else { throw APIError.tooLarge }
        return data
    }

    /// Upload the original, then the display and thumbnail derivatives. Each request is
    /// retried after brief network failures; repeats are idempotent on the server (the same
    /// original bytes map to the same photo, and an identical derivative is skipped).
    public func uploadPhoto(_ upload: PhotoUpload, to activityId: String, attempts: Int = 3,
                            retryDelay: Duration = .seconds(1),
                            checkActive: () async throws -> Void = {}) async throws -> ActivityPhoto {
        let path = "api/activities/\(activityId)/photos"
        var query: [URLQueryItem] = []
        if let captured = upload.capturedAt { query.append(URLQueryItem(name: "captured_at", value: captured)) }
        var photo: ActivityPhoto = try await retrying(attempts, retryDelay) {
            try await checkActive()
            return try await photoWrite("POST", path, query: query, body: upload.original, expect: [200, 201])
        }
        if photo.display?.sha256 != Self.sha256(upload.display) {
            photo = try await retrying(attempts, retryDelay) {
                try await checkActive()
                return try await photoWrite("PUT", "\(path)/\(photo.id)/display", body: upload.display, expect: [200])
            }
        }
        if photo.thumbnail?.sha256 != Self.sha256(upload.thumbnail) {
            let id = photo.id
            photo = try await retrying(attempts, retryDelay) {
                try await checkActive()
                return try await photoWrite("PUT", "\(path)/\(id)/thumbnail", body: upload.thumbnail, expect: [200])
            }
        }
        return photo
    }

    public func setPhotoOrder(_ activityId: String, photoIds: [String]) async throws -> ActivityPhotoList {
        let body = try JSONEncoder().encode(["photo_ids": photoIds])
        return try await photoWrite("PUT", "api/activities/\(activityId)/photos/order", body: body,
                                    contentType: "application/json", expect: [200])
    }

    public func setCoverPhoto(_ activityId: String, photoId: String) async throws -> ActivityPhotoList {
        try await photoWrite("POST", "api/activities/\(activityId)/photos/\(photoId)/cover", body: nil, expect: [200])
    }

    public func deletePhoto(_ activityId: String, photoId: String) async throws {
        let (data, response) = try await send("DELETE", "api/activities/\(activityId)/photos/\(photoId)")
        guard response.statusCode == 200 else { throw Self.photoFailure(response.statusCode, data) }
    }

    static func sha256(_ data: Data) -> String {
        SHA256.hash(data: data).map { String(format: "%02x", $0) }.joined()
    }

    private func photoWrite<T: Decodable>(_ method: String, _ path: String, query: [URLQueryItem] = [], body: Data?,
                                          contentType: String = "application/octet-stream", expect: Set<Int>) async throws -> T {
        let (data, response) = try await send(method, path, query: query, body: body, contentType: contentType, accept: "application/json")
        guard expect.contains(response.statusCode) else { throw Self.photoFailure(response.statusCode, data) }
        do { return try APIJSON.decoder().decode(T.self, from: data) }
        catch { throw APIError.invalidResponse }
    }

    static func photoFailure(_ status: Int, _ data: Data) -> Error {
        if status == 413 { return APIError.tooLarge }
        if status == 422, let body = try? JSONDecoder().decode([String: String].self, from: data), let detail = body["detail"] {
            return PhotoUploadError.rejected(detail)
        }
        return APIError.http(status)
    }

    /// Retry transient failures (network errors, HTTP 408/429/5xx); others fail at once.
    func retrying<T>(_ attempts: Int, _ delay: Duration, _ operation: () async throws -> T) async throws -> T {
        var attempt = 1
        while true {
            try Task.checkCancellation()
            do { return try await operation() }
            catch {
                try Task.checkCancellation()
                guard attempt < attempts, Self.isTransient(error) else { throw error }
                attempt += 1
                try await Task.sleep(for: delay * (attempt - 1))
            }
        }
    }

    static func isTransient(_ error: Error) -> Bool {
        if let url = error as? URLError { return url.code != .cancelled }
        if case APIError.http(let code) = error { return code == 408 || code == 429 || code >= 500 }
        return false
    }
}
