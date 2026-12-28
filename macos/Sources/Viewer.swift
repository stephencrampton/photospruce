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

/// Both layers share a fitted rectangle and zoom anchor so the divider never shifts detail.
struct Viewer: View {
    let photo: Photo
    let comparison: Comparison
    @State private var before: CGImage?
    @State private var after: CGImage?
    @State private var originalFailed = false
    @State private var resultFailed = false
    @State private var fraction = 0.5
    @State private var zoom: UnitPoint?

    var body: some View {
        ZStack {
            canvasColor
            if let before {
                GeometryReader { area in
                    let fit = min(area.size.width / CGFloat(before.width),
                                  area.size.height / CGFloat(before.height))
                    let size = CGSize(width: CGFloat(before.width) * fit, height: CGFloat(before.height) * fit)
                    layers(before, size)
                        .frame(width: size.width, height: size.height)
                        .position(x: area.size.width / 2, y: area.size.height / 2)
                }.padding(18)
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

    private func layer(_ image: CGImage) -> some View {
        Image(decorative: image, scale: 1)
            .resizable()
            .scaleEffect(zoom == nil ? 1 : 2.5, anchor: zoom ?? .center)
            .clipped()
    }

    private func layers(_ original: CGImage, _ size: CGSize) -> some View {
        ZStack {
            if let after, comparison != .original {
                layer(after)
                if comparison == .split {
                    layer(original).mask(alignment: .leading) {
                        Rectangle().frame(width: fraction * size.width)
                    }
                    HStack {
                        badge("Original")
                        Spacer()
                        badge(photo.unchanged ? "Unchanged" : "Enhanced")
                    }.padding(12).frame(maxHeight: .infinity, alignment: .top)
                    ZStack {
                        Rectangle().fill(.white).frame(width: 2)
                        Image(systemName: "chevron.left.chevron.right")
                            .font(.system(size: 12, weight: .bold))
                            .foregroundStyle(canvasColor)
                            .frame(width: 34, height: 34)
                            .background(.white, in: Circle())
                    }
                    .shadow(radius: 4, y: 1)
                    .position(x: fraction * size.width, y: size.height / 2)
                    .accessibilityLabel("Original percentage")
                    .accessibilityValue("\(Int(fraction * 100)) percent")
                    .accessibilityAdjustableAction {
                        fraction = min(1, max(0, fraction + ($0 == .increment ? 0.1 : -0.1)))
                    }
                }
            } else {
                layer(original)
            }
        }
        .contentShape(Rectangle())
        .gesture(DragGesture(minimumDistance: 2).onChanged { drag in
            guard comparison == .split, after != nil else { return }
            fraction = min(1, max(0, drag.location.x / size.width))
        })
        .onTapGesture(count: 2) { point in
            zoom = zoom == nil ? UnitPoint(x: point.x / size.width, y: point.y / size.height) : nil
        }
        .help("Drag to compare · Double-click to zoom in or out")
    }

    private func badge(_ title: String) -> some View {
        Text(title).font(.caption.weight(.medium)).padding(.horizontal, 9).padding(.vertical, 5)
            .background(.black.opacity(0.62), in: Capsule())
    }
}
