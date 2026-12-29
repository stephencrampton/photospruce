#if PHOTOSPRUCE_SMOKE && targetEnvironment(simulator)
import Foundation
import Photos

/// Only included in dedicated simulator test builds. Uses the production bridge.
func runSmokeTest() async {
    let root = URL.documentsDirectory.appendingPathComponent("Smoke/cases")
    let status = root.appendingPathComponent("status")
    do {
        if ProcessInfo.processInfo.environment["SPRUCE_TEST_ALBUM"] == "isolated" {
            try await testAlbum(root)
            try "passed".write(to: status, atomically: true, encoding: .utf8)
            return
        }
        let cases = try FileManager.default.contentsOfDirectory(at: root, includingPropertiesForKeys: nil)
        for item in cases.sorted(by: { $0.path < $1.path }) where item.hasDirectoryPath {
            let source = item.appendingPathComponent("original")
            if ["alpha", "face"].contains(item.lastPathComponent) {
                let edit = try await MobileEngine.shared.enhance(source, correction: .aggressive, upscale: true)
                guard let result = edit.result else { throw MobileEngine.Failure.write }
                try FileManager.default.moveItem(at: result, to: item.appendingPathComponent("2x.png"))
                if let score = edit.faceCompatibility {
                    try String(score).write(to: item.appendingPathComponent("compatibility"), atomically: true, encoding: .utf8)
                }
                try (edit.upscaleBackend ?? "unknown").write(to: item.appendingPathComponent("backend"), atomically: true, encoding: .utf8)
            }
            for level in Correction.allCases {
                let photo = try await MobileEngine.shared.enhance(source, correction: level)
                let name = level.rawValue
                if let result = photo.result {
                    try FileManager.default.moveItem(at: result, to: item.appendingPathComponent(name + ".output"))
                }
                let record = ["review": photo.review, "decision": [photo.unchanged ? "original" : "edited"]]
                try JSONEncoder().encode(record).write(to: item.appendingPathComponent(name + ".json"))
            }
        }
        try "passed".write(to: status, atomically: true, encoding: .utf8)
    } catch {
        try? error.localizedDescription.write(to: status, atomically: true, encoding: .utf8)
    }
}

/// Run only in the disposable simulator created by ios.Tests.album.
private func testAlbum(_ root: URL) async throws {
    guard PHPhotoLibrary.authorizationStatus(for: .readWrite) == .authorized else {
        throw AlbumError.access
    }
    let name = "Test " + UUID().uuidString
    let files = ["face.png", "faded.png", "noisy.png"].map { root.appendingPathComponent($0) }
    try await AlbumLibrary.save(files, albumName: name)
    guard let original = AlbumLibrary.albums().first(where: { $0.localizedTitle == name }) else {
        throw AlbumError.missing
    }
    let items = AlbumLibrary.items(in: original)
    guard items.count == 3 else { throw AlbumError.count }
    var edits = [URL]()
    for item in items {
        let photo = try await MobileEngine.shared.process(item, in: root, correction: .aggressive, upscale: true)
        guard let copy = photo.result else { throw AlbumError.edit }
        edits.append(copy)
    }
    let output = name + " – Enhanced"
    try await AlbumLibrary.save(Array(edits.prefix(2)), albumName: output)
    guard let copies = AlbumLibrary.albums().first(where: { $0.localizedTitle == output }),
          AlbumLibrary.items(in: copies).count == 2, AlbumLibrary.items(in: original).count == 3
    else { throw AlbumError.save }
}

private enum AlbumError: String, LocalizedError {
    case access, missing, count, edit, save
    var errorDescription: String? { "Album test failed at " + rawValue }
}
#endif
