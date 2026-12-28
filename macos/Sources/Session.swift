import AppKit
import SwiftUI
import UniformTypeIdentifiers

struct Photo: Identifiable {
    let id: URL
    var result: URL?
    var unchanged = false
    var review = [String]()
    var error: String?
}

private struct Event: Decodable {
    let photos: [String]?
    let index: Int?
    let result: String?
    let unchanged: Bool?
    let review: [String]?
    let error: String?
}

enum Comparison: String, CaseIterable {
    case original = "Original", split = "Split", sideBySide = "Side by Side", enhanced = "Enhanced"
}

enum Correction: String, CaseIterable {
    case conservative, aggressive

    var title: String { rawValue.capitalized }
    var hint: String {
        switch self {
        case .conservative: "Gentle adjustments to tone, colour and detail."
        case .aggressive: "Stronger adjustments for faded or low-contrast photos."
        }
    }
}

/// One window owns one Python process at a time. All photo edits happen in Python.
@MainActor
final class Session: ObservableObject {
    @Published private(set) var photos = [Photo]()
    @Published private(set) var source: URL?
    @Published private(set) var parent: URL?
    @Published private(set) var busy = false
    @Published private(set) var stopping = false
    @Published private(set) var completed = 0
    @Published private(set) var failed = 0
    @Published var selected = 0
    @Published var comparison = Comparison.split
    @Published var correction = Correction.conservative
    @Published private(set) var includeSubfolders = true
    @Published private(set) var resultCorrection: Correction?
    @Published var message: String?
    private var process: Process?
    private(set) var isFolder = false
    private var enhancing = false

    var current: Photo? { photos.indices.contains(selected) ? photos[selected] : nil }
    var action: String { isFolder ? "Enhance Folder" : "Enhance Photo" }
    var status: String {
        if stopping { return "Stopping…" }
        if busy && !enhancing { return "Finding photos…" }
        if busy { return "Enhancing \(min(completed + 1, photos.count)) of \(photos.count)…" }
        if completed > 0 {
            let saved = "\(completed - failed) of \(photos.count) saved"
            return failed > 0 ? "\(saved) · \(failed) failed" : saved
        }
        if isFolder { return photos.count == 1 ? "1 photo" : "\(photos.count) photos" }
        return "Originals stay untouched"
    }

    func choose(folder: Bool) {
        guard !busy else { return }
        let panel = NSOpenPanel()
        panel.canChooseDirectories = folder
        panel.canChooseFiles = !folder
        if folder {
            let levels = Correction.allCases
            let picker = NSSegmentedControl(labels: levels.map(\.title), trackingMode: .selectOne,
                                            target: nil, action: nil)
            picker.selectedSegment = levels.firstIndex(of: correction) ?? 0
            for (index, level) in levels.enumerated() {
                picker.setToolTip(level.hint, forSegment: index)
            }
            picker.setAccessibilityLabel("Folder correction")
            let label = NSTextField(labelWithString: "Folder correction")
            let subfolders = NSButton(checkboxWithTitle: "Include subfolders", target: nil, action: nil)
            subfolders.state = .on
            let options = NSStackView(views: [NSStackView(views: [label, picker]), subfolders])
            options.orientation = .vertical
            options.edgeInsets = NSEdgeInsets(top: 8, left: 12, bottom: 8, right: 12)
            options.setFrameSize(options.fittingSize)
            panel.accessoryView = options
            panel.isAccessoryViewDisclosed = true
            guard panel.runModal() == .OK, let url = panel.url,
                  levels.indices.contains(picker.selectedSegment) else { return }
            correction = levels[picker.selectedSegment]
            open(url, includeSubfolders: subfolders.state == .on)
        } else {
            panel.allowedContentTypes = [.jpeg, .png, .heic, .heif]
            if panel.runModal() == .OK, let url = panel.url { open(url) }
        }
    }

    func chooseDestination() {
        let panel = NSOpenPanel()
        panel.canChooseFiles = false
        panel.canChooseDirectories = true
        panel.canCreateDirectories = true
        panel.directoryURL = parent
        panel.prompt = "Save Here"
        if panel.runModal() == .OK { parent = panel.url }
    }

    func open(_ url: URL, includeSubfolders: Bool = true) {
        guard !busy, url.isFileURL else { return }
        source = url
        isFolder = (try? url.resourceValues(forKeys: [.isDirectoryKey]).isDirectory) == true
        self.includeSubfolders = includeSubfolders
        parent = url.deletingLastPathComponent()
        selected = 0
        photos = []
        start(enhance: false)
    }

    func setIncludeSubfolders(_ value: Bool) {
        guard isFolder, !busy, value != includeSubfolders else { return }
        includeSubfolders = value
        photos = []
        start(enhance: false)
    }

    func enhance() {
        guard !busy, current != nil else { return }
        if comparison != .sideBySide { comparison = .split }
        start(enhance: true)
    }

    func stop() {
        guard let process, process.isRunning, !stopping else { return }
        stopping = true
        process.interrupt()
    }

    private func start(enhance: Bool) {
        guard let source, let parent else { return }
        completed = 0
        failed = 0
        enhancing = enhance
        busy = true
        message = nil
        let task = Process()
        task.executableURL = Bundle.main.resourceURL!.appendingPathComponent("runtime/bin/python3.12")
        var args = ["-I", "-B", "-u", "-m", "photospruce.presentation.desktop", source.path]
        if isFolder && !includeSubfolders { args.append("--no-subfolders") }
        if enhance { args += ["--output-parent", parent.path, "--correction", correction.rawValue] }
        task.arguments = args
        let output = Pipe()
        task.standardOutput = output
        task.standardInput = FileHandle.nullDevice
        process = task
        do {
            try task.run()
        } catch {
            finish(error.localizedDescription)
            return
        }

        // Drain the pipe off the UI thread, even for a large folder manifest.
        DispatchQueue.global(qos: .userInitiated).async {
            let reader = output.fileHandleForReading
            var pending = Data()
            let decoder = JSONDecoder()
            while true {
                let bytes = reader.availableData
                if bytes.isEmpty { break }
                pending.append(bytes)
                while let end = pending.firstIndex(of: 10) {
                    if let event = try? decoder.decode(Event.self, from: pending[..<end]) {
                        DispatchQueue.main.async { self.receive(event) }
                    }
                    pending.removeSubrange(...end)
                }
            }
            task.waitUntilExit()
            DispatchQueue.main.async {
                self.finish(task.terminationStatus == 0 ? nil : "The photo engine stopped unexpectedly.")
            }
        }
    }

    private func receive(_ event: Event) {
        if let paths = event.photos {
            let previous = current?.id
            resultCorrection = enhancing ? correction : nil
            photos = paths.map { Photo(id: URL(fileURLWithPath: $0)) }
            selected = photos.firstIndex { $0.id == previous } ?? 0
        } else if let i = event.index, photos.indices.contains(i) {
            photos[i].error = event.error
            photos[i].result = event.result.map { URL(fileURLWithPath: $0) }
            photos[i].unchanged = event.unchanged ?? false
            photos[i].review = event.review ?? []
            completed += 1
            if event.error != nil { failed += 1 }
        } else {
            message = event.error
        }
    }

    private func finish(_ error: String?) {
        if !stopping, message == nil { message = error }
        busy = false
        stopping = false
        process = nil
    }
}
