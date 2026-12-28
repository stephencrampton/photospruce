import SwiftUI

let jade = Color(red: 0.46, green: 0.88, blue: 0.70)
let canvasColor = Color(red: 0.055, green: 0.075, blue: 0.075)
private let panel = Color(red: 0.102, green: 0.126, blue: 0.125)

@main
struct PhotoSpruce: App {
    @StateObject private var session = Session()

    var body: some Scene {
        Window("PhotoSpruce", id: "main") {
            Workspace(session: session)
                .preferredColorScheme(.dark)
                .onReceive(NotificationCenter.default.publisher(for: NSApplication.willTerminateNotification)) { _ in
                    session.stop()
                }
                .onOpenURL { url in session.open(url) }
        }
        .defaultSize(width: 1040, height: 740)
        .windowStyle(.hiddenTitleBar)
        .commands {
            CommandGroup(replacing: .newItem) {
                Button("Open Photo…") { session.choose(folder: false) }.keyboardShortcut("o")
                Button("Open Folder…") { session.choose(folder: true) }.keyboardShortcut("o", modifiers: [.command, .shift])
            }
        }
    }
}

private struct ActionStyle: ButtonStyle {
    var primary = true
    @Environment(\.isEnabled) var enabled

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(.system(size: 14, weight: .semibold))
            .frame(minWidth: 110, minHeight: 40)
            .padding(.horizontal, 16)
            .foregroundStyle(primary ? canvasColor : .white)
            .background(primary ? jade : .white.opacity(0.10), in: RoundedRectangle(cornerRadius: 10))
            .opacity(enabled ? (configuration.isPressed ? 0.7 : 1) : 0.5)
    }
}

struct Workspace: View {
    @ObservedObject var session: Session
    @State private var targeted = false

    var body: some View {
        VStack(spacing: 0) {
            if let photo = session.current {
                toolbar(photo)
                Divider()
                Viewer(photo: photo, comparison: session.comparison).id(photo.id)
                if session.photos.count > 1 { Filmstrip(session: session) }
                Divider()
                controls
            } else if session.isFolder, let folder = session.source, !session.includeSubfolders, !session.busy {
                ContentUnavailableView {
                    Label(folder.lastPathComponent, systemImage: "folder")
                } description: {
                    Text("No photos at this level. Turn on Include subfolders to search inside this folder.")
                } actions: {
                    Button("Open Folder…") { session.choose(folder: true) }
                }
                Divider()
                controls
            } else {
                welcome
            }
        }
        .frame(minWidth: 820, minHeight: 580)
        .background(panel.ignoresSafeArea())
        .tint(jade)
        .overlay { if targeted { RoundedRectangle(cornerRadius: 16).strokeBorder(jade, lineWidth: 3) } }
        .dropDestination(for: URL.self) { urls, _ in
            guard !session.busy, let url = urls.first else { return false }
            guard urls.count == 1 else {
                session.message = "Drop one photo or one folder at a time."
                return false
            }
            session.open(url)
            return true
        } isTargeted: { targeted = $0 && !session.busy }
        .alert("PhotoSpruce", isPresented: Binding(get: { session.message != nil },
                                                   set: { if !$0 { session.message = nil } })) {
            Button("OK") { session.message = nil }
        } message: { Text(session.message ?? "") }
    }

    private var welcome: some View {
        VStack(spacing: 0) {
            HStack(spacing: 7) {
                Image(nsImage: NSApplication.shared.applicationIconImage).resizable().frame(width: 26, height: 26)
                Text("PhotoSpruce").font(.system(size: 16, weight: .semibold))
            }.padding(.top, 12)
            Spacer()
            Landscape().padding(.bottom, 40)
            Text("Bring your photos to life")
                .font(.system(size: 33, weight: .semibold, design: .rounded))
            Text("Drop a photo or folder here, or choose one below.")
                .font(.system(size: 15)).foregroundStyle(.secondary).padding(.top, 10)
            HStack(spacing: 12) {
                Button { session.choose(folder: false) } label: { Label("Open Photo", systemImage: "photo") }
                    .buttonStyle(ActionStyle())
                Button { session.choose(folder: true) } label: { Label("Open Folder", systemImage: "folder") }
                    .buttonStyle(ActionStyle(primary: false))
            }
            .disabled(session.busy).padding(.top, 28)
            Group {
                if session.busy {
                    HStack { ProgressView().controlSize(.small); Text(session.status) }
                } else {
                    Text("JPEG   ·   PNG   ·   HEIC   ·   HEIF").font(.caption.weight(.medium)).tracking(1)
                }
            }.foregroundStyle(.secondary).frame(height: 56)
            Spacer()
            Label("Processed on your Mac. Originals stay untouched.", systemImage: "lock")
                .foregroundStyle(.secondary).font(.callout).padding(.bottom, 24)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(RadialGradient(colors: [Color(red: 0.12, green: 0.22, blue: 0.2), canvasColor],
                                   center: UnitPoint(x: 0.5, y: 0.35), startRadius: 0, endRadius: 520)
                        .ignoresSafeArea())
    }

    private func toolbar(_ photo: Photo) -> some View {
        HStack(spacing: 16) {
            Menu {
                Button("Open Photo…") { session.choose(folder: false) }
                Button("Open Folder…") { session.choose(folder: true) }
            } label: { Label("Open", systemImage: "folder") }
                .fixedSize().disabled(session.busy)
            VStack(alignment: .leading, spacing: 3) {
                Text(photo.id.lastPathComponent).fontWeight(.semibold).truncationMode(.middle)
                if photo.unchanged {
                    Text("Original kept").foregroundStyle(jade)
                } else if !photo.review.isEmpty {
                    Text("Check result · " + photo.review.joined(separator: ", ")).foregroundStyle(.orange)
                } else {
                    Text(photo.id.deletingLastPathComponent().lastPathComponent).foregroundStyle(.secondary)
                }
            }.lineLimit(1)
            Spacer()
            if let result = photo.result {
                Picker("View", selection: $session.comparison) {
                    ForEach(Comparison.allCases, id: \.self) { Text($0.rawValue) }
                }.labelsHidden().pickerStyle(.segmented).fixedSize()
                Button { NSWorkspace.shared.activateFileViewerSelecting([result]) } label: {
                    Label("Show in Finder", systemImage: "arrow.up.forward.square")
                }
            } else {
                Text("Original").foregroundStyle(.secondary)
            }
        }.padding(.horizontal, 22).frame(height: 56)
    }

    private var controls: some View {
        HStack(spacing: 20) {
            VStack(alignment: .leading, spacing: 5) {
                Text(session.isFolder ? "Folder correction" : "Correction")
                    .font(.caption).foregroundStyle(.secondary)
                Picker("Correction", selection: $session.correction) {
                    ForEach(Correction.allCases, id: \.self) { level in
                        Text(level.title).tag(level)
                    }
                }.labelsHidden().pickerStyle(.segmented).fixedSize().help(session.correction.hint)
                if session.isFolder {
                    Toggle("Include subfolders", isOn: Binding(
                        get: { session.includeSubfolders }, set: session.setIncludeSubfolders
                    )).toggleStyle(.checkbox)
                }
            }.disabled(session.busy)
            if let parent = session.parent {
                VStack(alignment: .leading, spacing: 6) {
                    Text("Save in").font(.caption).foregroundStyle(.secondary)
                    Button { session.chooseDestination() } label: {
                        Label(parent.lastPathComponent, systemImage: "folder")
                            .lineLimit(1).truncationMode(.middle)
                        Image(systemName: "chevron.down").font(.caption2)
                    }
                    .buttonStyle(.plain).disabled(session.busy).help(parent.path)
                }
            }
            Spacer()
            VStack(alignment: .trailing, spacing: 5) {
                if let level = session.resultCorrection, session.completed > session.failed {
                    Text("\(level.title) results").foregroundStyle(.secondary)
                }
                Text(session.status).monospacedDigit().foregroundStyle(.secondary)
                if session.busy {
                    ProgressView(value: Double(session.completed), total: Double(session.photos.count))
                        .frame(width: 135).controlSize(.small)
                }
            }.font(.callout)
            if session.busy {
                Button("Stop") { session.stop() }.disabled(session.stopping)
                    .buttonStyle(ActionStyle(primary: false))
            } else {
                Button { session.enhance() } label: { Label(session.action, systemImage: "wand.and.stars") }
                    .buttonStyle(ActionStyle())
                    .disabled(session.current == nil)
                    .keyboardShortcut(.return, modifiers: .command)
            }
        }.padding(.horizontal, 22).frame(height: 84)
    }
}

/// A pair of small vector prints keeps the drop target independent of user photos.
private struct Landscape: View {
    var body: some View {
        ZStack {
            RoundedRectangle(cornerRadius: 12)
                .fill(LinearGradient(colors: [.gray, .white], startPoint: .leading, endPoint: .trailing))
                .frame(width: 176, height: 128).rotationEffect(.degrees(-12)).offset(x: -16, y: -6)
            Canvas { context, size in
                let rect = CGRect(origin: .zero, size: size)
                context.fill(Path(rect), with: .linearGradient(
                    Gradient(colors: [Color(red: 0.31, green: 0.74, blue: 0.71), Color(red: 1, green: 0.9, blue: 0.7)]),
                    startPoint: .zero, endPoint: CGPoint(x: 0, y: 84)))
                context.fill(Path(ellipseIn: CGRect(x: 101, y: 16, width: 34, height: 34)),
                             with: .color(Color(red: 1, green: 0.94, blue: 0.73)))
                func ridge(_ points: [CGPoint], _ color: Color) {
                    var path = Path()
                    path.addLines(points + [CGPoint(x: size.width, y: size.height), CGPoint(x: 0, y: size.height)])
                    path.closeSubpath()
                    context.fill(path, with: .color(color))
                }
                ridge([.init(x: 0, y: 76), .init(x: 52, y: 25), .init(x: 90, y: 60),
                       .init(x: 114, y: 44), .init(x: 164, y: 75)], Color(red: 0.32, green: 0.62, blue: 0.55))
                ridge([.init(x: 0, y: 50), .init(x: 92, y: 84), .init(x: 164, y: 53)],
                      Color(red: 0.13, green: 0.46, blue: 0.41))
                let pine = Color(red: 0.02, green: 0.24, blue: 0.22)
                ridge([.init(x: 0, y: 76), .init(x: 90, y: 104), .init(x: 164, y: 81)], pine)
                for (x, y) in [(5, 55), (26, 26), (45, 56), (59, 74), (138, 63), (155, 48)] {
                    for i in 0...2 {
                        let top = CGFloat(y + i * (100 - y) / 4)
                        let width = CGFloat((100 - y) * (4 + i)) / 30
                        var tree = Path()
                        tree.move(to: CGPoint(x: CGFloat(x), y: top))
                        tree.addLine(to: CGPoint(x: CGFloat(x) - width, y: top + width * 3))
                        tree.addLine(to: CGPoint(x: CGFloat(x) + width, y: top + width * 3))
                        context.fill(tree, with: .color(pine))
                    }
                }
            }
            .frame(width: 164, height: 116).clipShape(RoundedRectangle(cornerRadius: 7)).padding(6)
            .background(.white, in: RoundedRectangle(cornerRadius: 12)).shadow(radius: 8, y: 4)
            .rotationEffect(.degrees(7)).offset(x: 13, y: 3)
        }.shadow(color: .black.opacity(0.22), radius: 15, y: 9).accessibilityHidden(true)
    }
}
