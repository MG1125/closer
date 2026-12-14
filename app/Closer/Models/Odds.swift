import Foundation

/// Same math as engine/closer/odds.py, so the app and the engine agree to the decimal.
enum Odds {
    static func decimal(_ american: Int) -> Double {
        american > 0 ? 1 + Double(american) / 100 : 1 + 100 / Double(abs(american))
    }

    static func implied(_ american: Int) -> Double { 1 / decimal(american) }

    static func american(fromProbability p: Double) -> Int {
        let d = 1 / min(max(p, 0.001), 0.999)
        return d >= 2 ? Int(((d - 1) * 100).rounded()) : Int((-100 / (d - 1)).rounded())
    }

    /// Expected profit per 1 unit staked.
    static func ev(probability p: Double, american: Int) -> Double { p * decimal(american) - 1 }

    /// Full-Kelly fraction of bankroll.
    static func kelly(probability p: Double, american: Int) -> Double {
        let b = decimal(american) - 1
        return max(0, (p * (b + 1) - 1) / b)
    }

    /// Shin de-vig of a two-way market. Returns the home team's fair probability.
    static func shinHome(home: Int, away: Int) -> Double {
        let q = [implied(home), implied(away)]
        let total = q[0] + q[1]
        func probs(_ z: Double) -> [Double] {
            q.map { (sqrt(z * z + 4 * (1 - z) * $0 * $0 / total) - z) / (2 * (1 - z)) }
        }
        var lo = 0.0, hi = 0.4
        for _ in 0..<60 {
            let z = (lo + hi) / 2
            if probs(z).reduce(0, +) > 1 { lo = z } else { hi = z }
        }
        let p = probs((lo + hi) / 2)
        return p[0] / (p[0] + p[1])
    }

    static func overround(home: Int, away: Int) -> Double { implied(home) + implied(away) - 1 }

    static func text(_ american: Int) -> String { american > 0 ? "+\(american)" : "\(american)" }

    /// Price CLV: how much better the price taken was than the close. +5% = beat the close by 5%.
    static func clv(taken: Int, closing: Int) -> Double { decimal(taken) / decimal(closing) - 1 }
}

/// What the app recommends for one game, under the user's own thresholds.
struct Evaluation: Sendable {
    enum Side: String, Sendable { case home, away }

    let side: Side?
    let price: Int?
    let probability: Double
    let ev: Double
    let stakeFraction: Double

    init(game: GameLine, minEV: Double, kellyMult: Double, maxFrac: Double) {
        let evH = Odds.ev(probability: game.pModelHome, american: game.mlHome)
        let evA = Odds.ev(probability: 1 - game.pModelHome, american: game.mlAway)
        let inBand: (Int) -> Bool = { (-500...500).contains($0) }
        let h = inBand(game.mlHome) ? evH : -Double.infinity
        let a = inBand(game.mlAway) ? evA : -Double.infinity

        var side: Side? = nil
        var price: Int? = nil
        var p = 0.0
        var ev = max(evH, evA)
        if h >= a, h > minEV {
            side = .home; price = game.mlHome; p = game.pModelHome; ev = h
        } else if a > minEV {
            side = .away; price = game.mlAway; p = 1 - game.pModelHome; ev = a
        }
        self.side = side
        self.price = price
        self.probability = p
        self.ev = ev
        self.stakeFraction = price.map { min(kellyMult * Odds.kelly(probability: p, american: $0), maxFrac) } ?? 0
    }
}
