import SwiftUI

// Visual language: near-black ground with two soft color fields so the glass
// has something to refract, one signal-orange accent (Braun-style) for edges,
// monospaced digits everywhere numbers are compared.

extension ShapeStyle where Self == Color {
    static var closerAccent: Color { Color(red: 1.0, green: 0.38, blue: 0.13) }
    static var closerModel: Color { Color(red: 0.42, green: 0.72, blue: 1.0) }
    static var closerMarket: Color { Color(white: 0.72) }
    static var closerPositive: Color { Color(red: 0.36, green: 0.86, blue: 0.58) }
    static var closerNegative: Color { Color(red: 1.0, green: 0.42, blue: 0.42) }
}

struct CloserBackground: View {
    var body: some View {
        MeshGradient(
            width: 3, height: 3,
            points: [
                [0, 0], [0.5, 0], [1, 0],
                [0, 0.5], [0.62, 0.42], [1, 0.5],
                [0, 1], [0.5, 1], [1, 1],
            ],
            colors: [
                Color(red: 0.05, green: 0.06, blue: 0.10), Color(red: 0.08, green: 0.10, blue: 0.22), Color(red: 0.03, green: 0.04, blue: 0.08),
                Color(red: 0.10, green: 0.05, blue: 0.04), Color(red: 0.03, green: 0.03, blue: 0.05), Color(red: 0.06, green: 0.12, blue: 0.20),
                Color(red: 0.02, green: 0.02, blue: 0.03), Color(red: 0.18, green: 0.07, blue: 0.02), Color(red: 0.04, green: 0.05, blue: 0.09),
            ]
        )
        .ignoresSafeArea()
    }
}

extension View {
    /// Standard Liquid Glass card. Tint only to carry meaning (an actionable edge).
    func glassCard(cornerRadius: CGFloat = 22, tint: Color? = nil, padding: CGFloat = 16) -> some View {
        self
            .padding(padding)
            .frame(maxWidth: .infinity, alignment: .leading)
            .glassEffect(tint.map { Glass.regular.tint($0.opacity(0.22)) } ?? Glass.regular,
                         in: .rect(cornerRadius: cornerRadius))
    }

    /// Glass behind a whole screen's scroll content.
    func closerScreen() -> some View {
        self
            .scrollContentBackground(.hidden)
            .background { CloserBackground() }
    }
}

/// Circular team monogram.
struct TeamBadge: View {
    let abbr: String
    var size: CGFloat = 40

    var body: some View {
        Text(abbr)
            .font(.system(size: size * 0.32, weight: .bold, design: .rounded))
            .minimumScaleFactor(0.6)
            .frame(width: size, height: size)
            .glassEffect(.regular, in: .circle)
    }
}

/// Away on the left, home on the right. Bar = model; tick = market.
struct ProbabilityBar: View {
    let pModelHome: Double
    let pMarketHome: Double
    var height: CGFloat = 10

    var body: some View {
        GeometryReader { geo in
            let w = geo.size.width
            ZStack(alignment: .leading) {
                Capsule().fill(.white.opacity(0.10))
                Capsule()
                    .fill(Color.closerModel.gradient)
                    .frame(width: w * pModelHome)
                    .frame(maxWidth: .infinity, alignment: .trailing)
                Rectangle()
                    .fill(Color.closerMarket)
                    .frame(width: 2, height: height + 8)
                    .offset(x: w * (1 - pMarketHome) - 1)
            }
        }
        .frame(height: height)
        .accessibilityElement()
        .accessibilityLabel("Model gives the home team \(Fmt.pct(pModelHome)); market gives \(Fmt.pct(pMarketHome))")
    }
}

/// Small glass pill for EV and status.
struct Pill: View {
    let text: String
    var tint: Color? = nil

    var body: some View {
        Text(text)
            .font(.caption.weight(.semibold).monospacedDigit())
            .padding(.horizontal, 10)
            .padding(.vertical, 5)
            .glassEffect(tint.map { Glass.regular.tint($0.opacity(0.35)) } ?? Glass.regular, in: .capsule)
    }
}

enum Fmt {
    static func pct(_ x: Double, digits: Int = 1) -> String {
        x.formatted(.percent.precision(.fractionLength(digits)))
    }

    static func signedPct(_ x: Double, digits: Int = 1) -> String {
        (x >= 0 ? "+" : "") + pct(x, digits: digits)
    }

    static func money(_ x: Double) -> String {
        x.formatted(.currency(code: "USD").precision(.fractionLength(0...2)))
    }

    static func kickoff(_ g: GameLine) -> String {
        guard let d = g.startDate else { return g.start }
        return g.hasKickoffTime
            ? d.formatted(.dateTime.weekday(.abbreviated).hour().minute())
            : d.formatted(.dateTime.weekday(.abbreviated).month().day())
    }
}
