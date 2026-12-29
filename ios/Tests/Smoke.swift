import Foundation
import ImageIO

@main
struct Smoke {
    static func main() throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: false)
        defer { try? FileManager.default.removeItem(at: root) }
        let clean = Tone(black: 1, median: 127, white: 254, clip: 0, grain: 0, detail: 8)
        precondition(clean.curve(.aggressive) == nil)
        precondition(!clean.accepts(Tone(black: 0, median: 127, white: 255, clip: 0.1, grain: 0, detail: 8)))
        // Lab plan_for + tone_curve, rounded to 8-bit offsets at these input levels.
        let faded = Tone(black: 75, median: 128, white: 181, clip: 0, grain: 0, detail: 0)
        let dark = Tone(black: 0, median: 48, white: 96, clip: 0, grain: 0, detail: 0)
        let levels = [0, 32, 64, 96, 128, 160, 192, 224, 255]
        for (tone, correction, offsets) in [
            (faded, Correction.conservative, [0, -14, -27, -20, -1, 18, 26, 13, 0]),
            (faded, .aggressive, [0, -22, -44, -31, -1, 29, 42, 21, 0]),
            (dark, .conservative, [0, 30, 50, 64, 56, 46, 33, 19, 0]),
            (dark, .aggressive, [0, 50, 82, 101, 86, 69, 50, 28, 0])
        ] {
            let curve = tone.curve(correction)!
            precondition(levels.map { curve[$0] } == offsets)
        }
        for name in ["faded", "dark"] {
            let source = URL(fileURLWithPath: "docs/benchmarks/fixtures/\(name)-before.png")
            let data = try Data(contentsOf: source)
            let url = root.appendingPathComponent(source.lastPathComponent)
            try data.write(to: url)
            var results: [Data] = []
            for level in Correction.allCases {
                guard let result = try MobileEngine.enhance(url, correction: level),
                      let output = CGImageSourceCreateWithURL(result as CFURL, nil),
                      let image = CGImageSourceCreateImageAtIndex(output, 0, nil)
                else { fatalError("Expected an edit for \(name) at \(level)") }
                precondition(image.width == 1024 && image.height == 768)
                results.append(try Data(contentsOf: result))
            }
            let unchanged = try Data(contentsOf: url)
            precondition(data == unchanged && results[0] != results[1])
        }
        print("Mobile engine passed.")
    }
}
