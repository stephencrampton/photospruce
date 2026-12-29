import Foundation
import CoreGraphics
import ImageIO
import UniformTypeIdentifiers

/// The global tone subset of Lab's restoration.py. No Python process or network on iOS.
struct Tone {
    let black, median, white, clip, grain, detail: Double
    var span: Double { white - black }

    func curve(_ correction: Correction) -> [Int]? {
        func unit(_ x: Double) -> Double { min(1, max(0, x)) }
        guard span >= 12, span >= min(65, 15 * grain) else { return nil }
        let strength = correction == .aggressive ? 1.0 : 0.63
        let haze = unit((black - 14) / 46) * unit((215 - median) / 55)
            * unit((span - 35) / 55) * strength
        guard haze > 0.04 || white < 226 else { return nil }
        let low = max(1, black)
        let high = min(254, white)
        let toe = max(1, black - min(max(0, black - 6) * 0.8, 51) * haze)
        let shoulder = min(254, white + min(max(0, 244 - white) * 0.78, 55) * strength * unit(span / 65))
        let lift = unit((119 - median) / 51) * unit((213 - white) / 65) * strength
        return (0...255).map { i in
            let x = Double(i)
            let y: Double
            if x < low { y = x * toe / low }
            else if x < high { y = toe + (shoulder - toe) * (x - low) / (high - low) }
            else { y = shoulder + (255 - shoulder) * (x - high) / (255 - high) }
            let raised = y + 47 * lift * pow(max(0, sin(.pi * y / 255)), 0.72)
            return Int(raised.rounded()) - i
        }
    }

    func accepts(_ result: Tone) -> Bool {
        guard result.clip <= clip + 0.005,
              result.grain <= max(grain * 1.4, grain + 1.25),
              detail <= 4 || result.detail >= detail * 0.72 else { return false }
        let recovery = (min(220, result.span) - min(220, span)) * 0.05
        return recovery + max(-3, min(4, (grain - result.grain) * 1.2)) > 0
    }
}

enum MobileEngine {
    enum Failure: LocalizedError {
        case unreadable, large, write
        var errorDescription: String? {
            switch self {
            case .unreadable: "Choose a readable still photo."
            case .large: "This photo exceeds the 26 megapixel limit. Try a smaller copy or use PhotoSpruce on Mac."
            case .write: "Couldn’t create the enhanced copy."
            }
        }
    }

    private static func light(_ p: UnsafePointer<UInt8>) -> Int {
        (77 * Int(p[0]) + 150 * Int(p[1]) + 29 * Int(p[2]) + 128) >> 8
    }

    /// Apply equal RGB offsets without pushing saturated channels out of gamut.
    private static func offset(_ p: UnsafePointer<UInt8>, _ curve: [Int]) -> Int {
        guard p[3] == 255 else { return 0 }
        return max(-Int(min(p[0], p[1], p[2])),
                   min(255 - Int(max(p[0], p[1], p[2])), curve[light(p)]))
    }

    /// Inspect identical native-size samples before and after applying a proposed curve.
    private static func measure(_ data: UnsafePointer<UInt8>, _ width: Int, _ height: Int,
                                _ curve: [Int]) -> Tone? {
        var levels = [Int](repeating: 0, count: 256)
        var edges = levels, noise = levels
        var count = 0, clipped = 0
        let step = max(1, max(width, height) / 640)
        for y in stride(from: 0, to: height, by: step) {
            for x in stride(from: 1, to: width - 1, by: step) {
                let p = data + (y * width + x) * 4
                guard p[3] == 255 else { continue }
                let delta = offset(p, curve)
                let luma = light(p) + delta
                levels[luma] += 1
                let left = light(p - 4) + offset(p - 4, curve)
                let right = light(p + 4) + offset(p + 4, curve)
                edges[abs(left - right) / 2] += 1
                noise[abs(2 * luma - left - right) / 2] += 1
                for c in 0..<3 {
                    let v = Int(p[c]) + delta
                    if v <= 1 || v >= 254 { clipped += 1 }
                }
                count += 1
            }
        }
        guard count > 0 else { return nil }
        func percentile(_ histogram: [Int], _ fraction: Double) -> Double {
            var remaining = Int(Double(count - 1) * fraction)
            for (i, n) in histogram.enumerated() {
                remaining -= n
                if remaining < 0 { return Double(i) }
            }
            return 255
        }
        return Tone(black: percentile(levels, 0.005), median: percentile(levels, 0.5),
                    white: percentile(levels, 0.995), clip: Double(clipped) / Double(count * 3),
                    grain: percentile(noise, 0.5), detail: percentile(edges, 0.97))
    }

    /// A nil URL means keep the source. The caller owns the temporary copy.
    static func enhance(_ url: URL, correction: Correction) throws -> URL? {
        guard let source = CGImageSourceCreateWithURL(url as CFURL, nil),
              let info = CGImageSourceCopyPropertiesAtIndex(source, 0, nil) as? [CFString: Any],
              let w = info[kCGImagePropertyPixelWidth] as? Int,
              let h = info[kCGImagePropertyPixelHeight] as? Int, w > 0, h > 0
        else { throw Failure.unreadable }
        guard w <= 26_000_000 / h else { throw Failure.large }
        let options: [CFString: Any] = [
            kCGImageSourceCreateThumbnailFromImageAlways: true,
            kCGImageSourceCreateThumbnailWithTransform: true,
            kCGImageSourceThumbnailMaxPixelSize: max(w, h)
        ]
        guard let input = CGImageSourceCreateThumbnailAtIndex(source, 0, options as CFDictionary),
              let space = CGColorSpace(name: CGColorSpace.sRGB),
              let context = CGContext(data: nil, width: input.width, height: input.height,
                                      bitsPerComponent: 8, bytesPerRow: input.width * 4, space: space,
                                      bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue),
              let pixels = context.data?.assumingMemoryBound(to: UInt8.self)
        else { throw Failure.unreadable }
        let width = input.width, height = input.height
        context.draw(input, in: CGRect(x: 0, y: 0, width: width, height: height))
        guard width > 2,
              let before = measure(pixels, width, height, Array(repeating: 0, count: 256)),
              let proposed = before.curve(correction) else { return nil }
        let trials = [proposed, proposed.map { $0 / 2 }]
        guard let curve = trials.first(where: { candidate in
            guard let after = measure(pixels, width, height, candidate) else { return false }
            return before.accepts(after)
        }) else { return nil }

        var transparent = false
        for i in 0..<(width * height) {
            let p = pixels + 4 * i
            if p[3] < 255 { transparent = true; continue }
            let delta = offset(p, curve)
            for c in 0..<3 { p[c] = UInt8(Int(p[c]) + delta) }
        }
        let output = url.deletingLastPathComponent().appendingPathComponent(UUID().uuidString)
            .appendingPathExtension(transparent ? "png" : "jpg")
        let format = transparent ? UTType.png : .jpeg
        guard let image = context.makeImage(),
              let writer = CGImageDestinationCreateWithURL(output as CFURL, format.identifier as CFString, 1, nil)
        else { throw Failure.write }
        CGImageDestinationAddImage(writer, image,
            [kCGImageDestinationLossyCompressionQuality: 0.96] as CFDictionary)
        guard CGImageDestinationFinalize(writer) else {
            try? FileManager.default.removeItem(at: output)
            throw Failure.write
        }
        return output
    }
}
