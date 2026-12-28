import SwiftUI
import ImageIO

/// ImageIO applies EXIF orientation and bounds memory independently of the full-size edit.
private func preview(_ url: URL, limit: Int) async -> CGImage? {
    guard let source = CGImageSourceCreateWithURL(url as CFURL, nil) else { return nil }
    let options: [CFString: Any] = [
        kCGImageSourceCreateThumbnailFromImageAlways: true,
        kCGImageSourceCreateThumbnailWithTransform: true,
        kCGImageSourceShouldCacheImmediately: true,
        kCGImageSourceThumbnailMaxPixelSize: limit
    ]
    return CGImageSourceCreateThumbnailAtIndex(source, 0, options as CFDictionary)
}

private struct Thumbnail: View {
    let url: URL
    @State private var image: CGImage?

    var body: some View {
        ZStack {
            if let image {
                Image(decorative: image, scale: 1).resizable().scaledToFill()
            } else {
                Image(systemName: "photo").foregroundStyle(.secondary)
            }
        }
        .frame(width: 64, height: 48)
        .clipShape(RoundedRectangle(cornerRadius: 6))
        .task(id: url) {
            let thumbnail = await preview(url, limit: 180)
            if !Task.isCancelled { image = thumbnail }
        }
        .onDisappear { image = nil }
    }
}

struct Filmstrip: View {
    @ObservedObject var session: Session

    var body: some View {
        HStack(spacing: 14) {
            Button { session.selected -= 1 } label: { Image(systemName: "chevron.left") }
                .keyboardShortcut(.leftArrow, modifiers: [])
                .disabled(session.selected == 0)
            ScrollViewReader { scroll in
                ScrollView(.horizontal) {
                    LazyHStack(spacing: 10) {
                        ForEach(session.photos.indices, id: \.self) { i in
                            let photo = session.photos[i]
                            Button { session.selected = i } label: {
                                Thumbnail(url: photo.id)
                                    .overlay(alignment: .bottomTrailing) {
                                        if photo.error != nil || photo.result != nil {
                                            Image(systemName: photo.error == nil
                                                  ? "checkmark.circle.fill" : "exclamationmark.circle.fill")
                                                .foregroundStyle(photo.error == nil ? jade : .orange, canvasColor)
                                                .padding(3)
                                        }
                                    }
                                    .padding(3)
                                    .overlay(RoundedRectangle(cornerRadius: 9)
                                        .strokeBorder(session.selected == i ? jade : .clear, lineWidth: 2))
                            }
                            .id(i)
                            .help(photo.error ?? photo.id.lastPathComponent)
                            .accessibilityLabel(photo.id.lastPathComponent)
                        }
                    }
                }
                .scrollIndicators(.hidden)
                .onChange(of: session.selected) { _, index in
                    withAnimation(.easeOut(duration: 0.2)) { scroll.scrollTo(index, anchor: .center) }
                }
            }
            Button { session.selected += 1 } label: { Image(systemName: "chevron.right") }
                .keyboardShortcut(.rightArrow, modifiers: [])
                .disabled(session.selected + 1 >= session.photos.count)
            Text("\(session.selected + 1) / \(session.photos.count)")
                .monospacedDigit().foregroundStyle(.secondary)
        }
        .buttonStyle(.plain)
        .padding(.horizontal, 24)
        .frame(height: 76)
    }
}

/// Each photo has a single zoom and pan position shared by every comparison mode.
struct Viewer: View {
    let photo: Photo
    let comparison: Comparison
    @State private var before: CGImage?
    @State private var after: CGImage?
    @State private var originalFailed = false
    @State private var resultFailed = false
    @State private var fraction = 0.5
    @State private var zoom = PhotoZoom()
    @GestureState private var drag: DragGesture.Value?
    @GestureState private var pinch: MagnifyGesture.Value?

    var body: some View {
        ZStack {
            canvasColor
            if let before {
                GeometryReader { area in
                    canvas(before, area.size)
                }.padding(.horizontal, 18).padding(.vertical, 12)
            } else if !originalFailed {
                ProgressView().controlSize(.small)
            }
            if originalFailed || resultFailed || photo.error != nil {
                Text(photo.error ?? "Couldn’t load this preview.")
                    .padding(12).background(.ultraThickMaterial, in: RoundedRectangle(cornerRadius: 8))
                    .padding()
            }
        }
        .task {
            let image = await preview(photo.id, limit: 4096)
            guard !Task.isCancelled else { return }
            before = image
            originalFailed = image == nil
        }
        .task(id: photo.result) {
            after = nil
            resultFailed = false
            guard let url = photo.result else { return }
            let image = await preview(url, limit: 4096)
            guard !Task.isCancelled else { return }
            after = image
            resultFailed = image == nil
        }
    }

    private func canvas(_ original: CGImage, _ area: CGSize) -> some View {
        let paired = comparison == .sideBySide && after != nil
        let split = comparison == .split && after != nil
        let gap: CGFloat = 12
        let pane = CGSize(width: max(1, paired ? (area.width - gap) / 2 : area.width),
                          height: max(1, area.height - 40))
        let ratio = min(pane.width / CGFloat(original.width), pane.height / CGFloat(original.height))
        let fit = CGSize(width: CGFloat(original.width) * ratio, height: CGFloat(original.height) * ratio)
        let visible = min(pane.width, fit.width * zoom.scale)
        let divider = (pane.width - visible) / 2 + visible * fraction
        func dividerFraction(_ value: DragGesture.Value) -> CGFloat? {
            guard split else { return nil }
            let onHandle = abs(value.startLocation.x - divider) <= 18
            guard onHandle || zoom.scale == 1 else { return nil }
            let delta = onHandle ? value.translation.width : value.location.x - divider
            return min(1, max(0, fraction + delta / visible))
        }
        func magnified(_ value: MagnifyGesture.Value) -> PhotoZoom {
            zoom.adjusted(fit: fit, pane: pane, scale: zoom.scale * value.magnification,
                          at: value.startLocation)
        }
        func panned(_ value: DragGesture.Value) -> PhotoZoom {
            zoom.adjusted(fit: fit, pane: pane, scale: zoom.scale, drag: value.translation)
        }
        let sliding = drag.flatMap(dividerFraction)
        let current = pinch.map(magnified) ?? (sliding == nil ? drag.map(panned) : nil) ?? zoom
        let width = min(pane.width, fit.width * current.scale)
        let line = (pane.width - width) / 2 + width * (sliding ?? fraction)

        func layer(_ image: CGImage) -> some View {
            Image(decorative: image, scale: 1).resizable()
                .frame(width: fit.width * current.scale, height: fit.height * current.scale)
                .offset(current.offset(fit: fit, pane: pane))
                .frame(width: pane.width, height: pane.height).clipped()
        }

        func interactive<Content: View>(_ content: Content) -> some View {
            content
                .contentShape(Rectangle())
                .gesture(DragGesture(minimumDistance: 2)
                    .updating($drag) { value, state, _ in state = value }
                    .onEnded { value in
                        if let position = dividerFraction(value) {
                            fraction = position
                        } else {
                            zoom = panned(value)
                        }
                    })
                .simultaneousGesture(MagnifyGesture()
                    .updating($pinch) { value, state, _ in state = value }
                    .onEnded { zoom = magnified($0) })
                .onTapGesture(count: 2) { point in
                    zoom = zoom.scale > 1 ? PhotoZoom() : zoom.adjusted(fit: fit, pane: pane, scale: 2.5, at: point)
                }
                .help(split ? "Drag the divider to compare · Double-click to zoom"
                            : "Double-click or pinch to zoom · Drag to pan")
        }

        let resultLabel = photo.unchanged ? "Unchanged" : "Enhanced"
        return VStack(spacing: 12) {
            if paired, let after {
                HStack(spacing: gap) {
                    interactive(layer(original).overlay(alignment: .topLeading) { badge("Original") })
                    interactive(layer(after).overlay(alignment: .topLeading) { badge(resultLabel) })
                }
            } else if split, let after {
                interactive(ZStack {
                    layer(after)
                    layer(original).mask(alignment: .leading) { Rectangle().frame(width: line) }
                    HStack {
                        badge("Original")
                        Spacer()
                        badge(resultLabel)
                    }.frame(maxHeight: .infinity, alignment: .top)
                    handle.position(x: line, y: pane.height / 2)
                }.frame(width: pane.width, height: pane.height))
            } else {
                interactive(layer(comparison == .enhanced ? after ?? original : original))
            }
            zoomControls(fit: fit, pane: pane, scale: current.scale, paired: paired)
                .frame(height: 28)
        }
    }

    private func zoomControls(fit: CGSize, pane: CGSize, scale: CGFloat, paired: Bool) -> some View {
        func setScale(_ value: CGFloat) {
            zoom = zoom.adjusted(fit: fit, pane: pane, scale: value)
        }
        return HStack(spacing: 12) {
            if paired {
                Label("Linked zoom", systemImage: "link")
                    .font(.callout).foregroundStyle(.secondary)
            }
            Button { setScale(zoom.scale / 1.5) } label: {
                Label("Zoom out", systemImage: "minus.magnifyingglass").labelStyle(.iconOnly)
            }.keyboardShortcut("-").disabled(scale <= 1)
            Slider(value: Binding(get: { scale }, set: setScale), in: PhotoZoom.range)
                .frame(width: 140).controlSize(.small).accessibilityLabel("Zoom")
            Button { setScale(zoom.scale * 1.5) } label: {
                Label("Zoom in", systemImage: "plus.magnifyingglass").labelStyle(.iconOnly)
            }.keyboardShortcut("=").disabled(scale >= PhotoZoom.range.upperBound)
            Text(String(format: "%.1f×", scale)).monospacedDigit().frame(width: 38)
            Button("Fit") { zoom = PhotoZoom() }.keyboardShortcut("0").disabled(scale <= 1)
        }.buttonStyle(.borderless)
    }

    private var handle: some View {
        ZStack {
            Rectangle().fill(.white).frame(width: 2)
            Image(systemName: "chevron.left.chevron.right")
                .font(.system(size: 12, weight: .bold))
                .foregroundStyle(canvasColor)
                .frame(width: 34, height: 34)
                .background(.white, in: Circle())
        }
        .shadow(radius: 4, y: 1)
        .accessibilityLabel("Original percentage")
        .accessibilityValue("\(Int(fraction * 100)) percent")
        .accessibilityAdjustableAction {
            fraction = min(1, max(0, fraction + ($0 == .increment ? 0.1 : -0.1)))
        }
    }

    private func badge(_ title: String) -> some View {
        Text(title).font(.caption.weight(.medium)).padding(.horizontal, 9).padding(.vertical, 5)
            .background(.black.opacity(0.62), in: Capsule()).padding(10)
    }
}
