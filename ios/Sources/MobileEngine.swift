import Foundation
import ImageIO
import UniformTypeIdentifiers

/// Serialize full-resolution edits across windows to limit peak memory.
actor MobileEngine {
    static let shared = MobileEngine()

    // Shared across windows. Only clear our own previous session on first use.
    static let scratch: URL = {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent("PhotoSpruceEdits")
        try? FileManager.default.removeItem(at: root)
        return root
    }()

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

    struct Decision: Decodable {
        let output: String?
        let upscale_backend: String?
        let face_compatibility: Double?
        let reasons: [String]
    }

    /// JPEG and PNG go straight to Pillow. ImageIO supplies an oriented lossless
    /// intermediate for HEIC and other formats that require Apple's decoders.
    private func prepare(_ url: URL) throws -> (URL, String) {
        guard let source = CGImageSourceCreateWithURL(url as CFURL, nil),
              let type = CGImageSourceGetType(source) as String?,
              let info = CGImageSourceCopyPropertiesAtIndex(source, 0, nil) as? [CFString: Any],
              let w = info[kCGImagePropertyPixelWidth] as? Int,
              let h = info[kCGImagePropertyPixelHeight] as? Int, w > 0, h > 0
        else { throw Failure.unreadable }
        guard w <= 26_000_000 / h else { throw Failure.large }
        if type == UTType.jpeg.identifier { return (url, "jpg") }
        if type == UTType.png.identifier { return (url, "png") }
        let options: [CFString: Any] = [
            kCGImageSourceCreateThumbnailFromImageAlways: true,
            kCGImageSourceCreateThumbnailWithTransform: true,
            kCGImageSourceThumbnailMaxPixelSize: max(w, h)
        ]
        let input = url.deletingLastPathComponent().appendingPathComponent(UUID().uuidString + ".png")
        guard let frame = CGImageSourceCreateThumbnailAtIndex(source, 0, options as CFDictionary),
              let writer = CGImageDestinationCreateWithURL(input as CFURL, UTType.png.identifier as CFString, 1, nil)
        else { throw Failure.unreadable }
        // ImageIO has already rotated the pixels. Preserve capture properties
        // in the lossless intermediate without applying the rotation twice.
        var tiff = info[kCGImagePropertyTIFFDictionary] as? [CFString: Any] ?? [:]
        tiff[kCGImagePropertyTIFFOrientation] = 1
        var metadata: [CFString: Any] = [kCGImagePropertyTIFFDictionary: tiff,
                                         kCGImagePropertyOrientation: 1]
        metadata[kCGImagePropertyExifDictionary] = info[kCGImagePropertyExifDictionary]
        metadata[kCGImagePropertyGPSDictionary] = info[kCGImagePropertyGPSDictionary]
        CGImageDestinationAddImage(writer, frame, metadata as CFDictionary)
        guard CGImageDestinationFinalize(writer) else {
            try? FileManager.default.removeItem(at: input)
            throw Failure.write
        }
        return (input, "jpg")
    }

    func enhance(_ url: URL, correction: Correction, upscale: Bool = false) throws -> Photo {
        let folder = url.deletingLastPathComponent()
        let (input, outputExtension) = try autoreleasepool { try prepare(url) }
        defer { if input != url { try? FileManager.default.removeItem(at: input) } }
        let destination = folder.appendingPathComponent(UUID().uuidString)
            .appendingPathExtension(outputExtension)
        let report = try PythonBridge.process(input.path, destination: destination.path,
                                              correction: correction.rawValue, upscale: upscale)
        let decision = try JSONDecoder().decode(Decision.self, from: Data(report.utf8))
        let result = decision.output.map { folder.appendingPathComponent($0) }
        return Photo(id: url, result: result, unchanged: result == nil, review: decision.reasons,
                     upscaleBackend: decision.upscale_backend, faceCompatibility: decision.face_compatibility)
    }
}
