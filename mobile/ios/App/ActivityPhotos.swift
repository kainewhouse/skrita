import SwiftUI
import PhotosUI
import SkritaCore

/// Photo count and cover for an activity card.
struct PhotoCardInfo: Equatable {
    let count: Int
    let coverId: String?
}

// MARK: Library access (roadmap item 10). Foreground reads/writes; nothing is cached offline.

extension LibraryModel {
    var supportsPhotos: Bool { isDemo || snapshot?.library.capabilities.features.contains("activity_photos") == true }
    var canEditPhotos: Bool { !isDemo && photoClient != nil && supportsPhotos }

    /// The fictional demo shows programmatically drawn photos on its newest ride only.
    var demoPhotoActivityId: String? {
        guard isDemo else { return nil }
        return snapshot?.library.activities.max { ($0.start ?? "") < ($1.start ?? "") }?.id
    }

    func photoInfo(_ activity: ActivitySummary) -> PhotoCardInfo {
        if let changed = photoOverrides[activity.id] { return changed }
        if isDemo {
            return activity.id == demoPhotoActivityId ? PhotoCardInfo(count: DemoPhotos.count, coverId: "demo-photo-1") : PhotoCardInfo(count: 0, coverId: nil)
        }
        return PhotoCardInfo(count: activity.photoCount ?? 0, coverId: activity.coverPhotoId)
    }

    func photos(for activity: ActivitySummary) async throws -> [ActivityPhoto] {
        if isDemo { return activity.id == demoPhotoActivityId ? DemoPhotos.photos(activityId: activity.id) : [] }
        guard supportsPhotos, let client = photoClient else { return [] }
        let current = photoGeneration
        let list = try await client.photos(activity.id)
        guard current == photoGeneration else { throw APIError.cancelled }
        notePhotos(list.photos, activityId: activity.id)
        return list.photos
    }

    func notePhotos(_ photos: [ActivityPhoto], activityId: String) {
        let info = PhotoCardInfo(count: photos.count, coverId: photos.first?.id)
        if photoOverrides[activityId] != info { photoOverrides[activityId] = info }
    }

    /// A display or thumbnail image, from the in-memory cache when possible.
    func photoImage(activityId: String, photoId: String, variant: PhotoImageVariant) async throws -> UIImage {
        let current = photoGeneration
        let epoch = previewEpoch
        let key = "\(current)|\(epoch)|\(activityId)|\(photoId)|\(variant.rawValue)" as NSString
        if let cached = PhotoImageCache.shared.object(forKey: key) { return cached }
        let data: Data
        if isDemo, let index = Int(photoId.replacingOccurrences(of: "demo-photo-", with: "")) {
            data = try await Task.detached { try DemoPhotos.jpeg(index: index - 1, variant: variant) }.value
        } else {
            guard let client = photoClient else { throw APIError.unauthorized }
            data = try await client.photoImage(activityId, photoId: photoId, variant: variant)
            guard current == photoGeneration else { throw APIError.cancelled }
        }
        try Task.checkCancellation()
        guard current == photoGeneration, epoch == previewEpoch else { throw APIError.cancelled }
        guard let image = UIImage(data: data) else { throw APIError.invalidResponse }
        let cost = image.cgImage.map { $0.bytesPerRow * $0.height } ?? data.count
        PhotoImageCache.shared.setObject(image, forKey: key, cost: cost)
        return image
    }

    func uploadPhoto(_ upload: PhotoUpload, to activity: ActivitySummary, generation: UUID) async throws {
        try Task.checkCancellation()
        guard generation == photoGeneration else { throw APIError.cancelled }
        guard canEditPhotos, let client = photoClient else { throw APIError.unauthorized }
        _ = try await client.uploadPhoto(upload, to: activity.id) {
            guard generation == self.photoGeneration else { throw APIError.cancelled }
        }
        guard generation == photoGeneration else { throw APIError.cancelled }
        PhotoImageCache.shared.removeAllObjects()
    }

    func deletePhoto(_ photo: ActivityPhoto) async throws {
        guard canEditPhotos, let client = photoClient else { throw APIError.unauthorized }
        let current = photoGeneration
        try await client.deletePhoto(photo.activityId, photoId: photo.id)
        guard current == photoGeneration else { throw APIError.cancelled }
    }

    func setPhotoOrder(_ activity: ActivitySummary, ids: [String]) async throws -> [ActivityPhoto] {
        guard canEditPhotos, let client = photoClient else { throw APIError.unauthorized }
        let current = photoGeneration
        let list = try await client.setPhotoOrder(activity.id, photoIds: ids)
        guard current == photoGeneration else { throw APIError.cancelled }
        notePhotos(list.photos, activityId: activity.id)
        return list.photos
    }

    func describePhotoError(_ error: Error) -> String {
        if let error = error as? PhotoUploadError { return error.localizedDescription }
        if let error = error as? PhotoProcessingError { return error.localizedDescription }
        return describe(error)
    }
}

@MainActor
enum PhotoImageCache {
    static let shared: NSCache<NSString, UIImage> = {
        let cache = NSCache<NSString, UIImage>()
        cache.countLimit = 60
        cache.totalCostLimit = 64 * 1024 * 1024
        return cache
    }()
}

// MARK: Per-screen state

@MainActor
final class ActivityPhotoState: ObservableObject {
    @Published var photos: [ActivityPhoto] = []
    @Published var pickerShown = false
    @Published var pickerItems: [PhotosPickerItem] = []
    @Published var viewing: String?
    @Published var status: String?
    @Published var error: String?
    @Published var loadError: String?

    func load(_ activity: ActivitySummary, model: LibraryModel) async {
        guard model.supportsPhotos else { photos = []; return }
        do {
            let loaded = try await model.photos(for: activity)
            try Task.checkCancellation()
            photos = loaded
            loadError = nil
        } catch {
            if !Task.isCancelled && !(error is CancellationError) { loadError = model.describePhotoError(error) }
        }
    }

    /// Foreground uploads, one photo at a time; each request retries brief network failures.
    func add(_ items: [PhotosPickerItem], to activity: ActivitySummary, model: LibraryModel) async {
        guard !items.isEmpty else { return }
        var failures: [String] = []
        let generation = model.photoGeneration
        for (index, item) in items.enumerated() {
            guard !Task.isCancelled, generation == model.photoGeneration else { status = nil; return }
            status = items.count == 1 ? "Adding photo" : "Adding photo \(index + 1) of \(items.count)"
            do {
                guard let data = try await item.loadTransferable(type: Data.self) else { throw PhotoProcessingError.unreadable }
                try await upload(data, to: activity, model: model, generation: generation)
            } catch {
                guard !Task.isCancelled, generation == model.photoGeneration else { status = nil; return }
                failures.append(items.count == 1 ? model.describePhotoError(error) : "Photo \(index + 1): \(model.describePhotoError(error))")
            }
        }
        await finish(activity, model: model, failures: failures, added: items.count - failures.count)
    }

    func upload(_ original: Data, to activity: ActivitySummary, model: LibraryModel, generation: UUID) async throws {
        let prepared = try await Task.detached(priority: .userInitiated) { try PhotoProcessing.prepare(original) }.value
        try await model.uploadPhoto(prepared, to: activity, generation: generation)
    }

    func finish(_ activity: ActivitySummary, model: LibraryModel, failures: [String], added: Int) async {
        status = nil
        await load(activity, model: model)
        if !failures.isEmpty {
            let prefix = added > 0 ? "\(added) added. " : ""
            error = prefix + failures.joined(separator: "\n") + "\nAdding the same photo again is safe."
        }
    }

    func delete(_ photo: ActivityPhoto, activity: ActivitySummary, model: LibraryModel) async {
        do {
            try await model.deletePhoto(photo)
            photos.removeAll { $0.id == photo.id }
            model.notePhotos(photos, activityId: activity.id)
            if photos.isEmpty { viewing = nil }
            else if viewing == photo.id { viewing = photos.first?.id }
        } catch { self.error = model.describePhotoError(error) }
        await load(activity, model: model)
    }

    /// Move a photo to `position` (0 is the cover).
    func move(_ photo: ActivityPhoto, to position: Int, activity: ActivitySummary, model: LibraryModel) async {
        var ids = photos.map(\.id)
        guard let from = ids.firstIndex(of: photo.id), (0..<ids.count).contains(position), from != position else { return }
        ids.remove(at: from)
        ids.insert(photo.id, at: position)
        do { photos = try await model.setPhotoOrder(activity, ids: ids) }
        catch { self.error = model.describePhotoError(error) }
    }
}

// MARK: Views

/// One header carousel page: the display image (thumbnail while loading).
struct PhotoPage: View {
    @EnvironmentObject private var model: LibraryModel
    let photo: ActivityPhoto
    var fit = false
    @State private var image: UIImage?
    @State private var failed = false

    var body: some View {
        ZStack {
            Color.black
            if let image {
                Image(uiImage: image).resizable().aspectRatio(contentMode: fit ? .fit : .fill)
                    .frame(maxWidth: .infinity, maxHeight: .infinity).clipped()
            } else if failed || (photo.display == nil && photo.thumbnail == nil) {
                Label("No preview for this photo yet", systemImage: "photo").font(.caption).foregroundStyle(.white.opacity(0.8))
            } else {
                ProgressView().tint(.white)
            }
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(photo.cover ? "Cover photo" : "Activity photo")
        .accessibilityIdentifier("activityPhoto")
        .task(id: "\(model.previewEpoch)|" + photo.id + (photo.display?.sha256 ?? "") + (photo.thumbnail?.sha256 ?? "")) {
            image = nil; failed = false
            if photo.thumbnail != nil, let small = try? await model.photoImage(activityId: photo.activityId, photoId: photo.id, variant: .thumbnail) {
                image = small
            }
            if photo.display != nil {
                do { image = try await model.photoImage(activityId: photo.activityId, photoId: photo.id, variant: .display) }
                catch { if image == nil && !Task.isCancelled { failed = true } }
            } else if image == nil { failed = true }
        }
    }
}

/// Full-screen viewer: swipe between photos; make cover, move and delete from its menu.
struct PhotoViewer: View {
    @EnvironmentObject private var model: LibraryModel
    let activity: ActivitySummary
    @ObservedObject var state: ActivityPhotoState
    @State private var confirmDelete = false

    private var current: ActivityPhoto? { state.photos.first { $0.id == state.viewing } }

    var body: some View {
        NavigationStack {
            TabView(selection: $state.viewing) {
                ForEach(state.photos) { photo in
                    PhotoPage(photo: photo, fit: true).tag(Optional(photo.id)).ignoresSafeArea(edges: .bottom)
                }
            }
            .tabViewStyle(.page(indexDisplayMode: .automatic))
            .background(Color.black)
            .navigationTitle(title).navigationBarTitleDisplayMode(.inline)
            .toolbarBackground(.visible, for: .navigationBar)
            .toolbar {
                ToolbarItem(placement: .topBarLeading) { Button("Done") { state.viewing = nil } }
                ToolbarItem(placement: .topBarTrailing) {
                    Menu {
                        if let current, model.canEditPhotos {
                            let index = state.photos.firstIndex(of: current) ?? 0
                            Button { Task { await state.move(current, to: 0, activity: activity, model: model) } } label: { Label("Make cover", systemImage: "star") }
                                .disabled(index == 0)
                            Button { Task { await state.move(current, to: index - 1, activity: activity, model: model) } } label: { Label("Move earlier", systemImage: "arrow.left") }
                                .disabled(index == 0)
                            Button { Task { await state.move(current, to: index + 1, activity: activity, model: model) } } label: { Label("Move later", systemImage: "arrow.right") }
                                .disabled(index == state.photos.count - 1)
                            Button(role: .destructive) { confirmDelete = true } label: { Label("Delete photo", systemImage: "trash") }
                        } else {
                            Text(model.isDemo ? "Demo photos cannot be changed" : "Editing photos needs a connected library")
                        }
                    } label: { Image(systemName: "ellipsis.circle") }
                    .accessibilityLabel("Photo actions")
                }
            }
            .confirmationDialog("Delete this photo?", isPresented: $confirmDelete, titleVisibility: .visible) {
                Button("Delete photo", role: .destructive) {
                    if let current { Task { await state.delete(current, activity: activity, model: model) } }
                }
            } message: { Text("The photo is removed from this activity. Its file is deleted when no other activity uses it.") }
        }
    }

    private var title: String {
        guard let current, let index = state.photos.firstIndex(of: current) else { return "Photo" }
        return "\(index + 1) of \(state.photos.count)" + (index == 0 ? " · Cover" : "")
    }
}

/// Picker, viewer, upload progress and errors for the activity screen.
struct ActivityPhotosModifier: ViewModifier {
    @EnvironmentObject private var model: LibraryModel
    let activity: ActivitySummary
    @ObservedObject var state: ActivityPhotoState

    func body(content: Content) -> some View {
        content
            .photosPicker(isPresented: $state.pickerShown, selection: $state.pickerItems, maxSelectionCount: 20,
                          selectionBehavior: .ordered, matching: .images, preferredItemEncoding: .current)
            .onChange(of: state.pickerItems) { _, items in
                guard !items.isEmpty else { return }
                state.pickerItems = []
                Task { await state.add(items, to: activity, model: model) }
            }
            .fullScreenCover(isPresented: Binding(get: { state.viewing != nil }, set: { if !$0 { state.viewing = nil } })) {
                PhotoViewer(activity: activity, state: state).environmentObject(model)
            }
            .alert("Photos", isPresented: Binding(get: { state.error != nil }, set: { if !$0 { state.error = nil } })) {
                Button("OK", role: .cancel) {}
            } message: { Text(state.error ?? "") }
            .safeAreaInset(edge: .bottom) {
                if let status = state.status {
                    Label { Text(status) } icon: { ProgressView() }
                        .font(.callout).padding(.horizontal, 16).padding(.vertical, 10)
                        .background(.regularMaterial, in: Capsule()).padding(.bottom, 8)
                        .accessibilityIdentifier("photoUploadStatus")
                }
            }
            .task(id: model.previewEpoch) { await state.load(activity, model: model) }
    }
}

extension View {
    func activityPhotos(_ activity: ActivitySummary, state: ActivityPhotoState) -> some View {
        modifier(ActivityPhotosModifier(activity: activity, state: state))
    }
}

/// Small cover thumbnail and count over an activity card's map. The map stays visible.
struct CardPhotoBadge: View {
    @EnvironmentObject private var model: LibraryModel
    let activity: ActivitySummary
    @State private var image: UIImage?

    var body: some View {
        let info = model.photoInfo(activity)
        if info.count > 0 {
            HStack(spacing: 6) {
                if let image {
                    Image(uiImage: image).resizable().scaledToFill().frame(width: 44, height: 44)
                        .clipShape(RoundedRectangle(cornerRadius: 6))
                }
                Label("\(info.count)", systemImage: "photo.on.rectangle").font(.caption).fontWeight(.semibold)
            }
            .padding(6)
            .background(.regularMaterial, in: RoundedRectangle(cornerRadius: 10))
            .padding(8)
            .accessibilityElement(children: .ignore)
            .accessibilityLabel(info.count == 1 ? "1 photo" : "\(info.count) photos")
            .accessibilityIdentifier("activityCardPhotos")
            .task(id: "\(model.previewEpoch)|\(info.coverId ?? "")") {
                image = nil
                guard let cover = info.coverId else { return }
                image = try? await model.photoImage(activityId: activity.id, photoId: cover, variant: .thumbnail)
            }
        }
    }
}

#if DEBUG
extension ActivityPhotoState {
    /// UI-test hook (`--uitest-synthetic-photo`): uploads a programmatically drawn photo
    /// through the same derivative and upload path as the picker, which UI tests cannot drive.
    func addSyntheticPhoto(to activity: ActivitySummary, model: LibraryModel) async {
        status = "Adding photo"
        var failures: [String] = []
        do {
            guard let image = DemoPhotos.image(index: photos.count, width: 1600, height: 1200) else { throw PhotoProcessingError.unreadable }
            try await upload(try PhotoProcessing.jpeg(image), to: activity, model: model, generation: model.photoGeneration)
        } catch { failures.append(model.describePhotoError(error)) }
        await finish(activity, model: model, failures: failures, added: 1 - failures.count)
    }
}
#endif
