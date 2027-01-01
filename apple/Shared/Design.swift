import SwiftUI

let jade = Color(red: 0.46, green: 0.88, blue: 0.70)
let canvasColor = Color(red: 0.055, green: 0.075, blue: 0.075)

struct Photo: Identifiable {
    let id: URL
    var result: URL?
    var unchanged = false
    var review = [String]()
    var error: String?
    var upscaleBackend: String?
    var faceCompatibility: Double?
    var scene: String?

    var faceSummary: String? {
        guard let score = faceCompatibility else { return nil }
        return "Facial structure · " + score.formatted(.number.precision(.fractionLength(2))) + " / 1"
    }
}

enum Comparison: String, CaseIterable {
    case original = "Original", split = "Split", sideBySide = "Side by Side", enhanced = "Enhanced"
}

enum Correction: String, CaseIterable {
    case conservative, aggressive, adaptive
    static let initial = Correction.aggressive

    var title: String { rawValue.capitalized }
    var hint: String {
        switch self {
        case .adaptive: "Adjust each photo for people, lighting and fine texture."
        case .conservative: "Gentle adjustments to tone, colour and detail."
        case .aggressive: "Richer colour, clearer shadows and more detail in small or overexposed faces."
        }
    }
}

struct ActionStyle: ButtonStyle {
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

/// A pair of small vector prints keeps the drop target independent of user photos.
struct Landscape: View {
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
