import CoreGraphics

/// Store the offset as a fraction of the scaled photo, independent of pane size.
struct PhotoZoom {
    static let range: ClosedRange<CGFloat> = 1...8
    private(set) var scale: CGFloat = 1
    private var displacement = CGSize.zero

    private func bounded(_ offset: CGSize, fit: CGSize, pane: CGSize) -> CGSize {
        let x = max(0, (fit.width * scale - pane.width) / 2)
        let y = max(0, (fit.height * scale - pane.height) / 2)
        return CGSize(width: min(x, max(-x, offset.width)), height: min(y, max(-y, offset.height)))
    }

    func offset(fit: CGSize, pane: CGSize) -> CGSize {
        let offset = CGSize(width: displacement.width * fit.width * scale,
                            height: displacement.height * fit.height * scale)
        return bounded(offset, fit: fit, pane: pane)
    }

    /// Keep the detail under the pointer stationary, unless an edge would enter the pane.
    func adjusted(fit: CGSize, pane: CGSize, scale requested: CGFloat,
                  at point: CGPoint? = nil, drag: CGSize = .zero) -> PhotoZoom {
        let next = min(Self.range.upperBound, max(Self.range.lowerBound, requested))
        guard next > 1, fit.width > 0, fit.height > 0 else { return PhotoZoom() }
        let ratio = next / scale
        let origin = CGPoint(x: pane.width / 2, y: pane.height / 2)
        let anchor = point ?? origin
        let old = offset(fit: fit, pane: pane)
        let x = old.width * ratio + (anchor.x - origin.x) * (1 - ratio) + drag.width
        let y = old.height * ratio + (anchor.y - origin.y) * (1 - ratio) + drag.height
        var result = PhotoZoom(scale: next)
        let offset = result.bounded(CGSize(width: x, height: y), fit: fit, pane: pane)
        result.displacement = CGSize(width: offset.width / (fit.width * next),
                                     height: offset.height / (fit.height * next))
        return result
    }
}
