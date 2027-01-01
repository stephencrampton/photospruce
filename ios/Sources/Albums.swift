import SwiftUI
import PhotosUI
import Photos

struct UpscaleToggle: View {
    @Binding var enabled: Bool
    var body: some View {
        Toggle(isOn: $enabled) {
            VStack(alignment: .leading, spacing: 2) {
                Text("AI 2×").font(.subheadline.bold())
                Text("Double width and height · up to 13 MP input")
                    .font(.caption).foregroundStyle(.secondary)
            }.multilineTextAlignment(.leading)
        }
    }
}

enum AlbumItem {
    case asset(PHAsset)
    case picked(PhotosPickerItem)

    func data() async throws -> Data {
        switch self {
        case .picked(let item):
            guard let data = try await item.loadTransferable(type: Data.self) else {
                throw MobileEngine.Failure.unreadable
            }
            return data
        case .asset(let asset):
            let options = PHImageRequestOptions()
            options.isNetworkAccessAllowed = true
            options.deliveryMode = .highQualityFormat
            options.version = .current
            return try await withCheckedThrowingContinuation { continuation in
                PHImageManager.default().requestImageDataAndOrientation(for: asset, options: options) {
                    data, _, _, info in
                    if let data {
                        continuation.resume(returning: data)
                    } else {
                        continuation.resume(throwing: info?[PHImageErrorKey] as? Error ?? MobileEngine.Failure.unreadable)
                    }
                }
            }
        }
    }
}

extension MobileEngine {
    func process(_ item: AlbumItem, in root: URL, settings: EditSettings) async throws -> Photo {
        let folder = root.appendingPathComponent(UUID().uuidString)
        let source = folder.appendingPathComponent("original")
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        do {
            try await item.data().write(to: source)
            let photo = try enhance(source, settings: settings)
            if photo.unchanged { try? FileManager.default.removeItem(at: folder) }
            return photo
        } catch {
            try? FileManager.default.removeItem(at: folder)
            throw error
        }
    }
}

enum AlbumLibrary {
    static func albums() -> [PHAssetCollection] {
        var found = [PHAssetCollection]()
        for result in [PHAssetCollection.fetchAssetCollections(with: .smartAlbum, subtype: .smartAlbumFavorites, options: nil),
                       PHAssetCollection.fetchAssetCollections(with: .album, subtype: .any, options: nil)] {
            result.enumerateObjects { album, _, _ in found.append(album) }
        }
        return found.sorted { ($0.localizedTitle ?? "").localizedStandardCompare($1.localizedTitle ?? "") == .orderedAscending }
    }

    static func items(in album: PHAssetCollection) -> [AlbumItem] {
        let options = PHFetchOptions()
        options.predicate = NSPredicate(format: "mediaType == %d", PHAssetMediaType.image.rawValue)
        let assets = PHAsset.fetchAssets(in: album, options: options)
        return (0..<assets.count).map { AlbumItem.asset(assets.object(at: $0)) }
    }

    static func save(_ urls: [URL], albumName name: String?, originals: [URL: PHAsset] = [:]) async throws {
        try await PHPhotoLibrary.shared().performChanges {
            let copies = urls.compactMap { url -> PHObjectPlaceholder? in
                let request = PHAssetCreationRequest.forAsset()
                // Photos may have a corrected date or location independent of the file.
                if let asset = originals[url] {
                    if let date = asset.creationDate { request.creationDate = date }
                    if let location = asset.location { request.location = location }
                }
                request.addResource(with: .photo, fileURL: url, options: nil)
                return request.placeholderForCreatedAsset
            }
            if let name {
                let album = PHAssetCollectionChangeRequest.creationRequestForAssetCollection(withTitle: name)
                album.addAssets(copies as NSArray)
            }
        }
    }
}

struct PhotoBatch: Identifiable {
    let id = UUID()
    let items: [AlbumItem]
    let title: String

    // Spread the examples over the selection without loading the full library.
    static func sampleIndices(count: Int) -> [Int] {
        guard count > 3 else { return Array(0..<count) }
        var positions = [0, count / 2, count - 1]
        for i in [1, 3, 5, 7] {
            let position = i * count / 8
            if !positions.contains(position) { positions.append(position) }
        }
        return positions
    }
}

struct AlbumWorkspace: View {
    @Environment(\.dismiss) private var dismiss
    @Environment(\.verticalSizeClass) private var vertical
    @State private var settings = EditSettings()
    @State private var guideWithSamples = false
    @State private var pending: PhotoBatch?
    @State private var albums = [PHAssetCollection]()
    @State private var picked = [PhotosPickerItem]()
    @State private var access: PHAuthorizationStatus?
    @State private var root = MobileEngine.scratch.appendingPathComponent(UUID().uuidString)
    @State private var photos = [Photo]()
    @State private var selected = Set<URL>()
    @State private var originals = [URL: PHAsset]()
    @State private var index = 0
    @State private var comparison = Comparison.split
    @State private var progress = 0
    @State private var total = 0
    @State private var unchanged = 0
    @State private var failed = 0
    @State private var firstError: String?
    @State private var running = false
    @State private var stopping = false
    @State private var saving = false
    @State private var message: String?
    @State private var confirmClose = false
    @State private var saved = false
    @State private var albumTitle = ""

    var body: some View {
        NavigationStack {
            Group {
                if running {
                    VStack(spacing: 18) {
                        ProgressView(value: Double(progress), total: Double(max(1, total)))
                        Text("Enhancing \(min(total, progress + 1)) of \(total)…").monospacedDigit()
                        Text("Keep PhotoSpruce open. You can review the copies before saving.")
                            .font(.footnote).foregroundStyle(.secondary)
                        Button(stopping ? "Stopping after this photo…" : "Stop") { stopping = true }
                            .disabled(stopping)
                    }.multilineTextAlignment(.center).padding(32)
                } else if !photos.isEmpty {
                    if vertical == .compact {
                        HStack {
                            viewer
                            ScrollView { review }.frame(maxWidth: 300)
                        }
                    } else {
                        VStack(spacing: 0) { viewer; review }
                    }
                } else {
                    chooser
                }
            }
            .background(canvasColor)
            .navigationTitle(photos.isEmpty ? "Choose Album" : albumTitle)
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Done") {
                        if photos.isEmpty || saved { close() } else { confirmClose = true }
                    }.disabled(running || saving)
                }
                if !photos.isEmpty && !running {
                    ToolbarItem(placement: .primaryAction) {
                        Picker("Compare", selection: $comparison) {
                            ForEach(Comparison.allCases, id: \.self) { Text($0.rawValue).tag($0) }
                        }.pickerStyle(.menu)
                    }
                }
            }
            .confirmationDialog("Discard unsaved edits?", isPresented: $confirmClose, titleVisibility: .visible) {
                Button("Discard Edits", role: .destructive) { close() }
            }
            .alert("PhotoSpruce", isPresented: Binding(
                get: { message != nil }, set: { if !$0 { message = nil } }
            )) { Button("OK") { message = nil } } message: { Text(message ?? "") }
            .sheet(item: $pending) { batch in
                LightingEditor(settings: settings, batch: batch) { lighting in
                    settings.lighting = lighting
                    Task { await run(batch.items, title: batch.title) }
                }
            }
            .onChange(of: picked) { _, items in
                if !items.isEmpty {
                    picked = []
                    start(items.map(AlbumItem.picked), title: "Selected Photos")
                }
            }
        }
    }

    private var chooser: some View {
        List {
            Section {
                AdjustmentControls(settings: $settings)
                Toggle("Guide with samples", isOn: $guideWithSamples)
            } header: {
                Text("Enhancement")
            } footer: {
                Text(guideWithSamples
                     ? "Preview up to three photos and adjust the lighting for the whole batch before starting."
                     : "Enhance all selected photos automatically, then choose which copies to save.")
            }
            Section {
                if access == nil {
                    Button("Show My Albums") { Task { await loadAlbums() } }
                } else if access != .authorized {
                    Text("To see whole albums, allow full Photos access in Settings or select individual photos below.")
                } else if albums.isEmpty {
                    Text("No albums found. Select photos below.")
                }
                ForEach(albums, id: \.localIdentifier) { album in
                    Button {
                        let items = AlbumLibrary.items(in: album)
                        start(items, title: album.localizedTitle ?? "Photos")
                    } label: {
                        Label(album.localizedTitle ?? "Untitled", systemImage: "rectangle.stack")
                    }
                }
            } header: {
                Text("Albums")
            } footer: {
                Text("Tap an album to enhance its still photos. Review the results before saving copies. Originals stay untouched.")
            }
            Section {
                PhotosPicker(selection: $picked, maxSelectionCount: nil, matching: .images, preferredItemEncoding: .current) {
                    Label("Select Multiple Photos", systemImage: "photo.on.rectangle")
                }
            } footer: { Text("Use the system picker without granting full library access.") }
        }
    }

    @MainActor private func loadAlbums() async {
        let status = await PHPhotoLibrary.requestAuthorization(for: .readWrite)
        access = status
        guard status == .authorized else { return }
        albums = AlbumLibrary.albums()
    }

    private var viewer: some View {
        Viewer(photo: photos[index], comparison: comparison).id(photos[index].id)
    }

    private var review: some View {
        let photo = photos[index]
        return VStack(spacing: 10) {
            Text("\(progress) processed · \(unchanged) unchanged · \(failed) failed")
                .font(.caption).foregroundStyle(.secondary)
            if let scene = photo.scene { Text(scene).font(.caption).foregroundStyle(jade) }
            if let summary = photo.faceSummary {
                Text(summary).font(.caption.monospacedDigit()).foregroundStyle(.secondary)
            }
            if !photo.review.isEmpty {
                Text("Check result · " + photo.review.joined(separator: ", "))
                    .foregroundStyle(.orange).font(.caption)
            }
            HStack {
                Button { index -= 1 } label: { Label("Previous", systemImage: "chevron.left") }
                    .disabled(index == 0)
                Spacer()
                Text("\(index + 1) of \(photos.count)").monospacedDigit()
                Spacer()
                Button { index += 1 } label: { Label("Next", systemImage: "chevron.right") }
                    .disabled(index + 1 == photos.count)
            }.labelStyle(.iconOnly).buttonStyle(.bordered)
            if saved {
                Label("Copies saved to Photos", systemImage: "checkmark.circle").foregroundStyle(jade)
            } else {
                HStack {
                    Button {
                        if !selected.insert(photo.id).inserted { selected.remove(photo.id) }
                    } label: {
                        Label("Include", systemImage: selected.contains(photo.id) ? "checkmark.circle.fill" : "circle")
                    }
                    Spacer()
                    Button(selected.count == photos.count ? "Deselect All" : "Select All") {
                        selected = selected.count == photos.count ? [] : Set(photos.map(\.id))
                    }
                }
                Button { Task { await save() } } label: {
                    Text(saving ? "Saving…" : "Save \(selected.count) \(selected.count == 1 ? "Copy" : "Copies")")
                }.buttonStyle(ActionStyle()).disabled(selected.isEmpty)
            }
        }.padding(16).frame(maxWidth: 480).disabled(saving)
    }

    @MainActor private func start(_ items: [AlbumItem], title: String) {
        guard !running, pending == nil else { return }
        guard !items.isEmpty else { message = "This album has no still photos."; return }
        if guideWithSamples {
            pending = PhotoBatch(items: items, title: title)
        } else {
            Task { await run(items, title: title) }
        }
    }

    @MainActor private func run(_ items: [AlbumItem], title: String) async {
        guard !running else { return }
        running = true
        stopping = false
        progress = 0
        failed = 0
        unchanged = 0
        firstError = nil
        total = items.count
        albumTitle = title
        for item in items {
            if stopping { break }
            do {
                let edit = try await MobileEngine.shared.process(item, in: root, settings: settings)
                if edit.unchanged {
                    unchanged += 1
                } else {
                    photos.append(edit)
                    if case .asset(let asset) = item, let url = edit.result { originals[url] = asset }
                    selected.insert(edit.id)
                }
            } catch {
                failed += 1
                if firstError == nil { firstError = error.localizedDescription }
            }
            progress += 1
        }
        running = false
        if let firstError {
            message = "\(failed) failed. First error — \(firstError)"
        } else if photos.isEmpty {
            message = "No edits to save. \(unchanged) originals kept."
        }
    }

    @MainActor private func save() async {
        guard !saving, !saved, !selected.isEmpty else { return }
        saving = true
        defer { saving = false }
        guard await PHPhotoLibrary.requestAuthorization(for: .addOnly) == .authorized else {
            message = "Allow adding to Photos in Settings to save copies."
            return
        }
        let urls = photos.filter { selected.contains($0.id) }.compactMap(\.result)
        let name = access == .authorized ? albumTitle + " – Enhanced" : nil
        do {
            try await AlbumLibrary.save(urls, albumName: name, originals: originals)
            saved = true
        } catch { message = error.localizedDescription }
    }

    private func close() {
        try? FileManager.default.removeItem(at: root)
        dismiss()
    }
}
