import SwiftUI
import PhotosUI
import Photos

@main
struct PhotoSpruce: App {
    var body: some Scene {
        WindowGroup {
            Workspace().preferredColorScheme(.dark).tint(jade)
                #if PHOTOSPRUCE_SMOKE && targetEnvironment(simulator)
                .task { await runSmokeTest() }
                #endif
        }
    }
}

private struct Workspace: View {
    @State private var selection: PhotosPickerItem?
    @State private var photo: Photo?
    @State private var comparison = Comparison.split
    @State private var correction = Correction.aggressive
    @State private var upscale = false
    @State private var showingAlbums = false
    @State private var showingPrivacy = false
    @State private var progress: String?
    @State private var message: String?
    @State private var saved = false
    @Environment(\.verticalSizeClass) private var vertical

    var body: some View {
        NavigationStack {
            ZStack {
                canvasColor.ignoresSafeArea()
                if let photo {
                    if vertical == .compact {
                        HStack(spacing: 0) {
                            viewer(photo)
                            ScrollView { controls(photo) }.frame(maxWidth: 280)
                        }
                    } else {
                        VStack(spacing: 0) {
                            viewer(photo)
                            controls(photo)
                        }
                    }
                } else {
                    welcome
                }
            }
            .navigationTitle("PhotoSpruce")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    Button { showingPrivacy = true } label: {
                        Label("Privacy Policy", systemImage: "hand.raised")
                    }
                }
                if let photo {
                    ToolbarItem(placement: .topBarLeading) {
                        PhotosPicker(selection: $selection, matching: .images, preferredItemEncoding: .current) {
                            Label("Open photo", systemImage: "photo.badge.plus")
                        }
                    }
                    ToolbarItem(placement: .topBarLeading) {
                        Button { showingAlbums = true } label: {
                            Label("Choose Album", systemImage: "rectangle.stack")
                        }
                    }
                    if photo.result != nil {
                        ToolbarItem(placement: .topBarTrailing) {
                            Picker("Compare", selection: $comparison) {
                                ForEach(Comparison.allCases, id: \.self) { Text($0.rawValue).tag($0) }
                            }.pickerStyle(.menu)
                        }
                    }
                }
            }
            .disabled(progress != nil)
            .overlay {
                if let progress {
                    ProgressView(progress).padding(24)
                        .background(.regularMaterial, in: RoundedRectangle(cornerRadius: 18))
                }
            }
            .onChange(of: selection) { _, item in
                if let item { Task { await open(item) } }
            }
            .fullScreenCover(isPresented: $showingAlbums) {
                AlbumWorkspace().preferredColorScheme(.dark).tint(jade)
            }
            .sheet(isPresented: $showingPrivacy) {
                NavigationStack {
                    List {
                        Section("On this device") {
                            Text("PhotoSpruce processes photos locally. It does not collect or share your photos, track you, or send analytics. It detects faces to check and improve detail without identifying anyone or keeping face profiles.")
                        }
                        Section("Your photo library") {
                            Text("Pick individual photos or grant full access to browse albums. You can change access in Settings. Photos may download originals from iCloud and sync saved copies according to your settings.")
                        }
                        Section("Copies and deletion") {
                            Text("Saved copies keep available camera details, capture dates and GPS locations. Sharing a copy can reveal where and when you took the photo. Review its location in Photos before sharing.")
                            Text("PhotoSpruce uses temporary files for editing. Closing an album or replacing a photo clears the previous edits. Remaining temporary edits are cleared when you start editing in a new session. Delete saved copies in Photos.")
                        }
                    }
                    .navigationTitle("Privacy Policy")
                    .toolbar { Button("Done") { showingPrivacy = false } }
                }
            }
            .onChange(of: correction) { _, _ in resetEdit() }
            .onChange(of: upscale) { _, _ in resetEdit() }
            .alert("PhotoSpruce", isPresented: Binding(
                get: { message != nil }, set: { if !$0 { message = nil } }
            )) { Button("OK") { message = nil } } message: { Text(message ?? "") }
        }
    }

    private func resetEdit() {
        if let url = photo?.result { try? FileManager.default.removeItem(at: url) }
        if let url = photo?.id { photo = Photo(id: url) }
        saved = false
    }

    private var welcome: some View {
        ViewThatFits(in: .vertical) {
            introduction
            ScrollView { introduction }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(RadialGradient(colors: [Color(red: 0.12, green: 0.22, blue: 0.2), canvasColor],
                                   center: UnitPoint(x: 0.5, y: 0.35), startRadius: 0, endRadius: 440)
                        .ignoresSafeArea())
    }

    private var introduction: some View {
        VStack(spacing: 20) {
            Landscape().padding(.vertical, 28)
            Text("Bring your photos to life")
                .font(.system(.title, design: .rounded, weight: .semibold))
            Text("Restore light, colour and detail in your photos.")
                .foregroundStyle(.secondary)
            PhotosPicker(selection: $selection, matching: .images, preferredItemEncoding: .current) {
                Label("Choose Photo", systemImage: "photo")
            }.buttonStyle(ActionStyle())
            Button { showingAlbums = true } label: {
                Label("Choose Album", systemImage: "rectangle.stack")
            }.buttonStyle(ActionStyle(primary: false))
            Label("Edited on this device. Your original stays untouched.", systemImage: "lock")
                .font(.footnote).foregroundStyle(.secondary)
        }.multilineTextAlignment(.center).frame(maxWidth: 360).padding(24)
    }

    private func viewer(_ photo: Photo) -> some View {
        Viewer(photo: photo, comparison: comparison).id(photo.id)
            .accessibilityLabel(photo.result == nil ? "Original" : comparison.rawValue)
    }

    private func controls(_ photo: Photo) -> some View {
        VStack(spacing: 14) {
            Picker("Correction", selection: $correction) {
                ForEach(Correction.allCases, id: \.self) { Text($0.title).tag($0) }
            }.pickerStyle(.segmented)
            UpscaleToggle(enabled: $upscale)
            if photo.unchanged {
                Label("Original kept", systemImage: "checkmark.circle").foregroundStyle(jade)
                Text("No safe improvement was found.").font(.footnote).foregroundStyle(.secondary)
            } else if let copy = photo.result {
                if let summary = photo.faceSummary {
                    Text(summary).font(.footnote.monospacedDigit()).foregroundStyle(.secondary)
                }
                if photo.review.isEmpty && photo.faceSummary == nil {
                    Text("Drag the divider in Split view or pinch to zoom.").font(.footnote).foregroundStyle(.secondary)
                } else if !photo.review.isEmpty {
                    Text("Check result · " + photo.review.joined(separator: ", "))
                        .font(.footnote).foregroundStyle(.orange)
                }
                Button { Task { await save(copy) } } label: {
                    Label(saved ? "Saved to Photos" : "Save a Copy", systemImage: saved ? "checkmark" : "square.and.arrow.down")
                }.buttonStyle(ActionStyle()).disabled(saved)
            } else {
                Text(correction.hint)
                    .font(.footnote).foregroundStyle(.secondary)
                Button { Task { await enhance(photo) } } label: {
                    Label("Enhance Photo", systemImage: "wand.and.stars")
                }.buttonStyle(ActionStyle())
            }
        }.multilineTextAlignment(.center).padding(18).frame(maxWidth: 520)
    }

    @MainActor private func open(_ item: PhotosPickerItem) async {
        guard progress == nil else { return }
        progress = "Opening photo…"
        defer { progress = nil; selection = nil }
        do {
            guard let data = try await item.loadTransferable(type: Data.self) else {
                throw MobileEngine.Failure.unreadable
            }
            let folder = MobileEngine.scratch.appendingPathComponent(UUID().uuidString)
            try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
            let url = folder.appendingPathComponent("original")
            do {
                try data.write(to: url, options: .atomic)
                guard await preview(url, limit: 96) != nil else { throw MobileEngine.Failure.unreadable }
            } catch {
                try? FileManager.default.removeItem(at: folder)
                throw error
            }
            if let previous = photo { try? FileManager.default.removeItem(at: previous.id.deletingLastPathComponent()) }
            photo = Photo(id: url)
            saved = false
            comparison = .split
        } catch { message = error.localizedDescription }
    }

    @MainActor private func enhance(_ source: Photo) async {
        guard progress == nil else { return }
        progress = "Enhancing and checking your photo…"
        defer { progress = nil }
        do {
            photo = try await MobileEngine.shared.enhance(source.id, correction: correction, upscale: upscale)
            comparison = .split
        } catch { message = error.localizedDescription }
    }

    @MainActor private func save(_ url: URL) async {
        guard progress == nil, !saved else { return }
        progress = "Saving a copy…"
        defer { progress = nil }
        guard await PHPhotoLibrary.requestAuthorization(for: .addOnly) == .authorized else {
            message = "Allow PhotoSpruce to add photos in Settings to save a copy."
            return
        }
        do {
            try await PHPhotoLibrary.shared().performChanges {
                PHAssetCreationRequest.forAsset().addResource(with: .photo, fileURL: url, options: nil)
            }
            saved = true
        } catch { message = error.localizedDescription }
    }
}
