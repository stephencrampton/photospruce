#if PHOTOSPRUCE_SMOKE && targetEnvironment(simulator)
import Foundation
import Photos
import CoreLocation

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
        try await testGuidance(root)
        let cases = try FileManager.default.contentsOfDirectory(at: root, includingPropertiesForKeys: nil)
        for item in cases.sorted(by: { $0.path < $1.path }) where item.hasDirectoryPath {
            let source = item.appendingPathComponent("original")
            if ["alpha", "face"].contains(item.lastPathComponent) {
                let edit = try await MobileEngine.shared.enhance(source, settings: EditSettings(.aggressive, upscale: true))
                guard let result = edit.result else { throw MobileEngine.Failure.write }
                try FileManager.default.moveItem(at: result, to: item.appendingPathComponent("2x.png"))
                if let score = edit.faceCompatibility {
                    try String(score).write(to: item.appendingPathComponent("compatibility"), atomically: true, encoding: .utf8)
                }
                try (edit.upscaleBackend ?? "unknown").write(to: item.appendingPathComponent("backend"), atomically: true, encoding: .utf8)
            }
            for level in [Preset.conservative, .aggressive] {
                let photo = try await MobileEngine.shared.enhance(source, settings: EditSettings(level))
                let name = level.correction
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

private func testGuidance(_ root: URL) async throws {
    func profile(_ area: CGFloat, _ human: Bool, _ edges: Double = 0) -> SceneProfile {
        SceneProfile.classify(faceArea: area, person: human, low: 35, median: 130,
                              high: 195, edgeFraction: edges)
    }
    let auto = EditSettings()
    guard PhotoBatch.sampleIndices(count: 2) == [0, 1],
          PhotoBatch.sampleIndices(count: 100).prefix(3) == [0, 50, 99],
          PhotoBatch.sampleIndices(count: 100).count <= 7,
          profile(0.1, true).resolve(auto).preset == .conservative,
          profile(0.01, false).subject == .people,
          profile(0, true).resolve(auto).lighting.shadows > 0,
          profile(0, false).resolve(auto).preset == .aggressive,
          profile(0, false, 0.5).resolve(auto).preset == .detail,
          profile(0.1, true).resolve(EditSettings(.backlit)) == EditSettings(.backlit)
    else { throw AlbumError.guidance }
    let source = root.appendingPathComponent("clean/original")
    let sample = try await MobileEngine.shared.thumbnail(.photo(source))
    defer { try? FileManager.default.removeItem(at: sample.url) }
    var guided = auto
    guided.lighting = Lighting(brightness: 30, shadows: 25, highlights: -20)
    let preview = try await MobileEngine.shared.enhance(sample.url, settings: guided, profile: sample.profile)
    defer { if let url = preview.result { try? FileManager.default.removeItem(at: url) } }
    let photo = try await MobileEngine.shared.enhance(source, settings: guided)
    guard let copy = photo.result, preview.result != nil, photo.scene == preview.scene,
          photo.scene != nil else { throw AlbumError.guidance }
    try FileManager.default.moveItem(at: copy, to: root.appendingPathComponent("guided.png"))
}

/// Run only in the disposable simulator created by ios.Tests.album.
private func testAlbum(_ root: URL) async throws {
    guard PHPhotoLibrary.authorizationStatus(for: .readWrite) == .authorized else {
        throw AlbumError.access
    }
    let name = "Test " + UUID().uuidString
    let files = ["rotated.jpg", "face.png", "noisy.png"].map { root.appendingPathComponent($0) }
    try await AlbumLibrary.save(files, albumName: name)
    guard let original = AlbumLibrary.albums().first(where: { $0.localizedTitle == name }) else {
        throw AlbumError.missing
    }
    let items = AlbumLibrary.items(in: original)
    guard items.count == 3 else { throw AlbumError.count }
    let sample = try await MobileEngine.shared.thumbnail(.album(items[0]))
    defer { try? FileManager.default.removeItem(at: sample.url) }
    var edits = [URL]()
    var originals = [URL: PHAsset]()
    var sawCapture = false
    for item in items {
        var settings = EditSettings(.adaptive, upscale: true)
        settings.lighting.shadows = 15
        let photo = try await MobileEngine.shared.process(item, in: root, settings: settings)
        guard let copy = photo.result else { throw AlbumError.edit }
        guard case .asset(let asset) = item else { throw AlbumError.missing }
        if let location = asset.location, let date = asset.creationDate,
           abs(location.coordinate.latitude - 50.208333) < 0.0001,
           Calendar.current.component(.year, from: date) == 2004 { sawCapture = true }
        originals[copy] = asset
        edits.append(copy)
    }
    guard sawCapture else { throw AlbumError.capture }
    let output = name + " – Enhanced"
    try await AlbumLibrary.save(Array(edits.prefix(2)), albumName: output, originals: originals)
    guard let copies = AlbumLibrary.albums().first(where: { $0.localizedTitle == output }),
          AlbumLibrary.items(in: copies).count == 2, AlbumLibrary.items(in: original).count == 3
    else { throw AlbumError.save }
    for (url, item) in zip(edits, AlbumLibrary.items(in: copies)) {
        guard case .asset(let copy) = item, let source = originals[url],
              copy.creationDate == source.creationDate,
              copy.location?.coordinate.latitude == source.location?.coordinate.latitude,
              copy.location?.coordinate.longitude == source.location?.coordinate.longitude
        else { throw AlbumError.metadata }
    }
}

private enum AlbumError: String, LocalizedError {
    case access, missing, count, edit, save, capture, metadata, guidance
    var errorDescription: String? { "Album test failed at " + rawValue }
}
#endif
