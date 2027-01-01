import SwiftUI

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
                if let summary = photo.faceSummary {
                    Text(summary).font(.caption.monospacedDigit()).foregroundStyle(.secondary)
                }
                if photo.unchanged {
                    Text("Original kept").foregroundStyle(jade)
                } else if !photo.review.isEmpty {
                    Text("Check result · " + photo.review.joined(separator: ", ")).foregroundStyle(.orange)
                } else if let scene = photo.scene {
                    Text(scene).foregroundStyle(.secondary)
                } else if photo.faceSummary == nil {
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
                Toggle("AI 2×", isOn: $session.upscale).toggleStyle(.checkbox)
                    .help("Double width and height using on-device AI. Up to 20 MP input.")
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
        }.padding(.horizontal, 22).frame(height: 108)
    }
}
