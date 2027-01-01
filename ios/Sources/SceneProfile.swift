import Vision

/// A local editing hint, discarded with the preview. No face identities or embeddings.
struct SceneProfile: Hashable {
    enum Subject: String { case scene = "Scene", people = "People in scene", portrait = "Portrait" }
    enum Light: String {
        case balanced = "Balanced", dim = "Low light", backlit = "Backlit"
        case bright = "Bright", flat = "Low contrast"
    }

    let subject: Subject
    let light: Light
    let detailed: Bool

    var summary: String {
        var labels = [subject.rawValue, light.rawValue]
        if detailed { labels.append("Fine texture") }
        return labels.joined(separator: " · ")
    }

    static func analyze(_ frame: CGImage) -> SceneProfile {
        let faces = VNDetectFaceRectanglesRequest()
        let people = VNDetectHumanRectanglesRequest()
        let handler = VNImageRequestHandler(cgImage: frame, options: [:])
        // A failed detection should never prevent a lighting or quality check.
        try? handler.perform([faces, people])
        let area = faces.results?.map { $0.boundingBox.width * $0.boundingBox.height }.max() ?? 0
        let person = people.results?.contains { $0.confidence >= 0.65 } ?? false

        // Use a small, fixed scale to count strong neighbouring differences.
        // Downsampling suppresses isolated sensor noise before measuring texture.
        let side = 128
        var pixels = [UInt8](repeating: 128, count: side * side)
        pixels.withUnsafeMutableBytes { bytes in
            guard let context = CGContext(data: bytes.baseAddress, width: side, height: side,
                bitsPerComponent: 8, bytesPerRow: side, space: CGColorSpaceCreateDeviceGray(),
                bitmapInfo: CGImageAlphaInfo.none.rawValue) else { return }
            context.interpolationQuality = .high
            context.draw(frame, in: CGRect(x: 0, y: 0, width: side, height: side))
        }
        var edges = 0
        for i in side..<pixels.count where i % side != 0 {
            let value = Int(pixels[i])
            if abs(value - Int(pixels[i - 1])) > 24 || abs(value - Int(pixels[i - side])) > 24 {
                edges += 1
            }
        }
        pixels.sort()
        return classify(faceArea: area, person: person, low: pixels[pixels.count / 20],
                        median: pixels[pixels.count / 2], high: pixels[pixels.count * 19 / 20],
                        edgeFraction: Double(edges) / Double((side - 1) * (side - 1)))
    }

    static func classify(faceArea: CGFloat, person: Bool, low: UInt8, median: UInt8,
                         high: UInt8, edgeFraction: Double) -> SceneProfile {
        let subject: Subject = faceArea >= 0.06 ? .portrait : (person || faceArea > 0 ? .people : .scene)
        let light: Light
        if low < 55 && median < 115 && high > 215 { light = .backlit }
        else if median < 82 { light = .dim }
        else if median > 180 { light = .bright }
        else if Int(high) - Int(low) < 85 { light = .flat }
        else { light = .balanced }
        return SceneProfile(subject: subject, light: light, detailed: edgeFraction > 0.28)
    }

    func resolve(_ requested: EditSettings) -> EditSettings {
        guard requested.preset == .adaptive else { return requested }
        // Retain the stronger small-face pass for people in the distance.
        // Keep close faces gentle and avoid smoothing busy natural textures.
        let base: Preset
        switch subject {
        case .portrait: base = .conservative
        case .people: base = .aggressive
        case .scene: base = detailed && light != .dim ? .detail : .aggressive
        }
        var edit = EditSettings(base, upscale: requested.upscale)
        var bias = Lighting()
        switch light {
        case .dim: bias = Lighting(brightness: 14, shadows: 12)
        case .backlit: bias = Lighting(shadows: 38, highlights: -25)
        case .bright: bias = Lighting(brightness: -10, highlights: -25)
        case .balanced, .flat: break // The engine already expands compressed tonal ranges.
        }
        if subject == .people { bias.shadows += 10 }
        edit.lighting = requested.lighting.adding(bias)
        return edit
    }
}

struct SamplePhoto {
    let url: URL
    let profile: SceneProfile
}
