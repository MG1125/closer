import SwiftData
import SwiftUI

struct LogBetSheet: View {
    let game: GameLine
    @State var isHome: Bool
    @State var price: Int
    @State private var stake: Double
    @State private var book = ""
    @Environment(\.modelContext) private var context
    @Environment(\.dismiss) private var dismiss

    init(game: GameLine, isHome: Bool, price: Int, suggestedStake: Double) {
        self.game = game
        _isHome = State(initialValue: isHome)
        _price = State(initialValue: price)
        _stake = State(initialValue: (suggestedStake * 100).rounded() / 100)
    }

    private var p: Double { isHome ? game.pModelHome : 1 - game.pModelHome }

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    Picker("Side", selection: $isHome) {
                        Text(game.away.name).tag(false)
                        Text(game.home.name).tag(true)
                    }
                    LabeledContent("Price") {
                        TextField("Price", value: $price, format: .number)
                            .multilineTextAlignment(.trailing)
                            #if os(iOS)
                            .keyboardType(.numbersAndPunctuation)
                            #endif
                    }
                    LabeledContent("Stake") {
                        TextField("Stake", value: $stake, format: .currency(code: "USD"))
                            .multilineTextAlignment(.trailing)
                            #if os(iOS)
                            .keyboardType(.decimalPad)
                            #endif
                    }
                    TextField("Book", text: $book)
                } footer: {
                    Text("Model \(Fmt.pct(p)) · EV \(Fmt.signedPct(Odds.ev(probability: p, american: price))) at \(Odds.text(price)). Add the closing price later to track CLV.")
                }
            }
            .scrollContentBackground(.hidden)
            .navigationTitle(game.matchup)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Save") {
                        context.insert(Bet(game: game, isHome: isHome, price: price, stake: stake,
                                           book: book.isEmpty ? game.book : book))
                        dismiss()
                    }
                    .disabled(stake <= 0 || abs(price) < 100)
                }
            }
        }
        .presentationDetents([.medium])
        #if os(macOS)
        .frame(minWidth: 420, minHeight: 320)
        #endif
    }
}
