import SwiftUI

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
