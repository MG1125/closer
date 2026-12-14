import Foundation
import SwiftData

enum BetResult: String, CaseIterable, Codable, Sendable {
    case open, won, lost, push
    var label: String { rawValue.capitalized }
}

/// One logged bet. Stored locally with SwiftData (add CloudKit later to sync iPhone and Mac).
@Model
final class Bet {
    var gameID: String
    var sport: String
    var matchup: String
    var pickTeam: String
    var isHome: Bool
    var price: Int
    var stake: Double
    var modelProbability: Double
    var book: String
    var placedAt: Date
    var closingPrice: Int?
    var resultRaw: String

    init(game: GameLine, isHome: Bool, price: Int, stake: Double, book: String) {
        gameID = game.id
        sport = game.sport
        matchup = game.matchup
        pickTeam = isHome ? game.home.abbr : game.away.abbr
        self.isHome = isHome
        self.price = price
        self.stake = stake
        modelProbability = isHome ? game.pModelHome : 1 - game.pModelHome
        self.book = book
        placedAt = .now
        closingPrice = nil
        resultRaw = BetResult.open.rawValue
    }

    var result: BetResult {
        get { BetResult(rawValue: resultRaw) ?? .open }
        set { resultRaw = newValue.rawValue }
    }

    var profit: Double {
        switch result {
        case .won: stake * (Odds.decimal(price) - 1)
        case .lost: -stake
        case .push, .open: 0
        }
    }

    var clv: Double? { closingPrice.map { Odds.clv(taken: price, closing: $0) } }
    var expectedValue: Double { Odds.ev(probability: modelProbability, american: price) }
}
