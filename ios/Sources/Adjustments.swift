import SwiftUI

struct Lighting: Equatable {
    var brightness = 0.0
    var shadows = 0.0
    var highlights = 0.0

    func adding(_ bias: Lighting) -> Lighting {
        func bound(_ value: Double) -> Double { min(100, max(-100, value)) }
        return Lighting(brightness: bound(brightness + bias.brightness),
                        shadows: bound(shadows + bias.shadows),
                        highlights: bound(highlights + bias.highlights))
    }
}

enum Preset: String, CaseIterable {
    case adaptive = "Adaptive"
    case conservative = "Conservative"
    case aggressive = "Aggressive"
    case detail = "Fine Detail"
    case backlit = "Backlit"
    case lowLight = "Low Light"

    var correction: String {
        switch self {
        case .detail: "detail"
        case .aggressive: Correction.aggressive.rawValue
        default: Correction.conservative.rawValue
        }
    }

    var lighting: Lighting {
        switch self {
        case .backlit: Lighting(shadows: 60, highlights: -35)
        case .lowLight: Lighting(brightness: 35, shadows: 30)
        default: Lighting()
        }
    }

    var hint: String {
        switch self {
        case .adaptive: "Adjust each photo for people, lighting and fine texture."
        case .conservative: Correction.conservative.hint
        case .aggressive: Correction.aggressive.hint
        case .detail: "Less smoothing for grass, hair and fine textures. May retain more grain."
        case .backlit: "Lift dark subjects and soften bright backgrounds."
        case .lowLight: "Brighten dim scenes and open up the shadows."
        }
    }
}

struct EditSettings: Equatable {
    var preset: Preset
    var lighting: Lighting
    var upscale: Bool

    init(_ preset: Preset = .adaptive, upscale: Bool = false) {
        self.preset = preset
        lighting = preset.lighting
        self.upscale = upscale
    }
}

struct AdjustmentControls: View {
    @Binding var settings: EditSettings
    var source: URL?
    @State private var editingLight = false

    var body: some View {
        HStack {
            Menu {
                Picker("Preset", selection: Binding(
                    get: { settings.preset },
                    set: { settings = EditSettings($0, upscale: settings.upscale) }
                )) {
                    ForEach(Preset.allCases, id: \.self) { Text($0.rawValue).tag($0) }
                }
            } label: {
                Label(settings.preset.rawValue, systemImage: "chevron.up.chevron.down")
            }.accessibilityLabel("Preset, " + settings.preset.rawValue)
            Spacer()
            Button { editingLight = true } label: {
                Label(settings.lighting == settings.preset.lighting ? "Lighting" : "Lighting •",
                      systemImage: "slider.horizontal.3")
            }
        }
        .buttonStyle(.borderless).font(.subheadline.weight(.semibold))
        .sheet(isPresented: $editingLight) {
            LightingEditor(settings: settings, source: source) { settings.lighting = $0 }
        }
        UpscaleToggle(enabled: $settings.upscale)
    }
}

enum LightingSample {
    case photo(URL)
    case album(AlbumItem)
}

struct LightingEditor: View {
    let settings: EditSettings
    let samples: [LightingSample]
    let batchSize: Int?
    let apply: (Lighting) -> Void
    @Environment(\.dismiss) private var dismiss
    @Environment(\.verticalSizeClass) private var vertical
    @State private var draft: Lighting
    @State private var thumbnails = [SamplePhoto]()
    @State private var index = 0
    @State private var loading = true

    init(settings: EditSettings, source: URL? = nil, batch: PhotoBatch? = nil,
         apply: @escaping (Lighting) -> Void) {
        self.settings = settings
        self.apply = apply
        batchSize = batch?.items.count
        if let batch {
            samples = PhotoBatch.sampleIndices(count: batch.items.count).map { .album(batch.items[$0]) }
        } else {
            samples = source.map { [.photo($0)] } ?? []
        }
        _draft = State(initialValue: settings.lighting)
    }

    var body: some View {
        NavigationStack {
            Group {
                if vertical == .compact && !samples.isEmpty {
                    HStack { gallery; controls }
                } else {
                    VStack {
                        if !samples.isEmpty { gallery }
                        controls
                    }
                }
            }
            .padding()
            .navigationTitle(batchSize == nil ? "Lighting" : "Sample photos")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
                ToolbarItem(placement: .confirmationAction) {
                    Button(batchSize == nil ? "Done" : "Enhance") {
                        dismiss()
                        apply(draft)
                    }.disabled(batchSize != nil && loading && thumbnails.isEmpty)
                }
            }
        }
        .task {
            var reserve = [SamplePhoto]()
            defer {
                for item in reserve { try? FileManager.default.removeItem(at: item.url) }
            }
            for sample in samples {
                if Task.isCancelled || thumbnails.count == 3 { break }
                guard let item = try? await MobileEngine.shared.thumbnail(sample) else { continue }
                if Task.isCancelled {
                    try? FileManager.default.removeItem(at: item.url)
                    return
                }
                if thumbnails.contains(where: { $0.profile == item.profile }) {
                    reserve.append(item)
                } else {
                    thumbnails.append(item)
                }
            }
            if Task.isCancelled { return }
            while thumbnails.count < 3 && !reserve.isEmpty {
                thumbnails.append(reserve.removeFirst())
            }
            loading = false
        }
        .onDisappear {
            for item in thumbnails { try? FileManager.default.removeItem(at: item.url) }
        }
    }

    private var gallery: some View {
        VStack {
            if thumbnails.isEmpty {
                if loading { ProgressView("Preparing preview…") }
                else { Text("Preview unavailable").foregroundStyle(.secondary) }
            } else {
                LightingPreview(thumbnail: thumbnails[index], settings: settings, draft: draft)
                    .id(thumbnails[index].url)
                if samples.count > 1 {
                    HStack {
                        Button { index -= 1 } label: { Label("Previous sample", systemImage: "chevron.left") }
                            .disabled(index == 0)
                        Spacer()
                        Text("Sample \(index + 1) of \(thumbnails.count)").monospacedDigit()
                        if loading { ProgressView().controlSize(.small) }
                        Spacer()
                        Button { index += 1 } label: { Label("Next sample", systemImage: "chevron.right") }
                            .disabled(index + 1 == thumbnails.count)
                    }.labelStyle(.iconOnly).buttonStyle(.bordered)
                }
            }
        }.frame(maxWidth: .infinity, maxHeight: .infinity)
    }

    private var controls: some View {
        ViewThatFits(in: .vertical) {
            sliders
            ScrollView { sliders }
        }.frame(maxWidth: 480)
    }

    private var sliders: some View {
        VStack(spacing: 14) {
            slider("Brightness", value: $draft.brightness)
            slider("Shadows", value: $draft.shadows)
            slider("Highlights", value: $draft.highlights)
            Button("Reset to " + settings.preset.rawValue) { draft = settings.preset.lighting }
                .disabled(draft == settings.preset.lighting)
            if let batchSize {
                Text("Adjust lighting for all \(batchSize) selected \(batchSize == 1 ? "photo" : "photos"). Review before saving.")
                    .font(.footnote).foregroundStyle(.secondary)
            } else if samples.isEmpty {
                Text("These adjustments apply to every photo you select.")
                    .font(.footnote).foregroundStyle(.secondary)
            }
        }.padding(.horizontal, 4)
    }

    private func slider(_ title: String, value: Binding<Double>) -> some View {
        VStack(spacing: 2) {
            HStack {
                Text(title)
                Spacer()
                Text(String(format: "%+.0f", value.wrappedValue)).monospacedDigit()
            }.font(.subheadline).accessibilityHidden(true)
            Slider(value: value, in: -100...100, step: 1)
                .accessibilityLabel(title).accessibilityValue(String(Int(value.wrappedValue)))
        }
    }
}

private struct LightingPreview: View {
    let thumbnail: SamplePhoto
    let settings: EditSettings
    let draft: Lighting
    @State private var original: CGImage?
    @State private var image: CGImage?
    @State private var showingOriginal = false
    @State private var note = "Preparing preview…"

    var body: some View {
        VStack {
            Text(thumbnail.profile.summary).font(.caption.weight(.medium)).foregroundStyle(jade)
            if let frame = showingOriginal ? original : image ?? original {
                Image(decorative: frame, scale: 1).resizable().scaledToFit()
            }
            HStack {
                Text(showingOriginal ? "Original" : note).foregroundStyle(.secondary)
                Spacer()
                Button(showingOriginal ? "Show edit" : "Show original") {
                    showingOriginal.toggle()
                }.disabled(image == nil)
            }.font(.caption)
        }
        .task { original = await preview(thumbnail.url, limit: 640) }
        .task(id: draft) {
            showingOriginal = false
            note = "Updating…"
            do {
                try await Task.sleep(for: .milliseconds(180))
                var edit = settings
                edit.lighting = draft
                edit.upscale = false
                let photo = try await MobileEngine.shared.enhance(thumbnail.url, settings: edit, profile: thumbnail.profile)
                defer { if let url = photo.result { try? FileManager.default.removeItem(at: url) } }
                let frame = await preview(photo.result ?? thumbnail.url, limit: 640)
                try Task.checkCancellation()
                guard let frame else { throw MobileEngine.Failure.unreadable }
                image = frame
                note = photo.unchanged ? "Original kept" : (settings.upscale ? "Preview before AI 2×" : "Preview")
            } catch {
                if !Task.isCancelled { image = nil; note = "Preview unavailable" }
            }
        }
    }
}
