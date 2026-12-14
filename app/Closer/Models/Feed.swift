import Foundation

// Mirrors engine/closer/feed.py. Decoded with .convertFromSnakeCase.

struct Slate: Codable, Hashable, Sendable {
    var generatedAt: String
    var engineVersion: String
    var productionModel: String
    var policy: Policy
    var games: [GameLine]
    var ratings: [String: RatingsTable]

    struct Policy: Codable, Hashable, Sendable {
        var minEv: Double
        var kellyMult: Double
        var maxFrac: Double
    }
}

struct Team: Codable, Hashable, Sendable {
    var abbr: String
    var name: String
}

struct Driver: Codable, Hashable, Sendable, Identifiable {
    var label: String
    var value: String
    var detail: String
    var id: String { label + value }
}

struct FeedPick: Codable, Hashable, Sendable {
    var side: String          // "home" | "away"
    var price: Int
    var ev: Double
    var kellyFraction: Double
}

struct GameLine: Codable, Hashable, Sendable, Identifiable {
    var id: String
    var sport: String
    var start: String
    var season: Int
    var home: Team
    var away: Team
    var mlHome: Int
    var mlAway: Int
    var book: String
    var spreadHome: Double?
    var pMarketHome: Double
    var pModelHome: Double
    var pChallengerHome: Double?
    var pFundamentalsHome: Double?
    var pSpreadHome: Double?
    var total: Double?
    var fairMlHome: Int
    var fairMlAway: Int
    var evHome: Double
    var evAway: Double
    var pick: FeedPick?
    var drivers: [Driver]

    var matchup: String { "\(away.abbr) @ \(home.abbr)" }

    var startDate: Date? {
        let full = ISO8601DateFormatter()
        if let d = full.date(from: start) { return d }
        let day = ISO8601DateFormatter()
        day.formatOptions = [.withFullDate]
        return day.date(from: String(start.prefix(10)))
    }

    var hasKickoffTime: Bool { start.count > 10 }
}

struct TeamRating: Codable, Hashable, Sendable, Identifiable {
    var abbr: String
    var name: String
    var rating: Double
    var sd: Double
    var id: String { abbr }
}

struct RatingsTable: Codable, Hashable, Sendable {
    var asOf: String
    var homeEdgePts: Double
    var teams: [TeamRating]
}

// MARK: - Health (backtest metrics)

struct Health: Codable, Sendable {
    var generatedAt: String
    var engineVersion: String
    var sports: [String: SportHealth]
}

struct SportHealth: Codable, Sendable {
    var games: Int
    var seasons: [Int]
    var avgOverround: Double
    var productionModel: String
    var models: [ModelMetric]
    var calibration: [CalibrationBin]
    var bySeason: [SeasonLoss]
    var bankroll: [BankrollPoint]
    var stackWeights: [StackWeight]
    var vigSensitivity: [VigLevel]
    var diffusion: Diffusion?
}

/// Spread-to-moneyline random-walk model: width exponent and key-number weights.
struct Diffusion: Codable, Sendable {
    var sigma0: Double
    var gamma: Double
    var gammaBySeason: [SeasonGamma]
    var fields: [KeyField]

    struct SeasonGamma: Codable, Sendable, Identifiable {
        var season: Int
        var gamma: Double
        var id: Int { season }
    }

    struct KeyField: Codable, Sendable, Identifiable {
        var margin: Int
        var weight: Double
        var id: Int { margin }
    }
}

struct ModelMetric: Codable, Sendable, Identifiable {
    var name: String
    var logLoss: Double
    var deltaVsMarket: Double
    var deltaLo: Double
    var deltaHi: Double
    var brier: Double
    var ece: Double
    var auc: Double
    var bets: Int?
    var roi: Double?
    var roiLo: Double?
    var roiHi: Double?
    var id: String { name }

    var displayName: String {
        switch name {
        case "market": "Market (no-vig close)"
        case "elo": "Elo"
        case "kalman": "Kalman ratings"
        case "gbm_fund": "GBM fundamentals"
        case "stack": "Stack · production"
        case "resid_gbm": "Residual GBM · challenger"
        case "spread": "Spread-implied (random walk)"
        case "xmkt": "Cross-market stack"
        default: name
        }
    }
}

struct CalibrationBin: Codable, Sendable, Identifiable {
    var predicted: Double
    var actual: Double
    var n: Int
    var id: Double { predicted }
}

struct SeasonLoss: Codable, Sendable, Identifiable {
    var season: Int
    var logLoss: Double
    var market: Double
    var id: Int { season }
}

struct BankrollPoint: Codable, Sendable, Identifiable {
    var date: String
    var value: Double
    var id: String { date }
    var day: Date? { Day.parse(date) }
}

struct StackWeight: Codable, Sendable, Identifiable {
    var season: Int
    var intercept: Double
    var market: Double
    var kalman: Double
    var id: Int { season }
}

struct VigLevel: Codable, Sendable, Identifiable {
    var label: String
    var bets: Int
    var roi: Double
    var roiLo: Double
    var roiHi: Double
    var id: String { label }
}

enum Day {
    static func parse(_ s: String) -> Date? {
        let f = ISO8601DateFormatter()
        f.formatOptions = [.withFullDate]
        return f.date(from: s)
    }
}
