import SwiftUI

struct GameDetailView: View {
    let game: GameLine
    @AppStorage(Prefs.bankroll) private var bankroll = Prefs.defaultBankroll
    @AppStorage(Prefs.kellyMult) private var kellyMult = Prefs.defaultKelly
    @AppStorage(Prefs.maxFrac) private var maxFrac = Prefs.defaultMaxFrac
    @AppStorage(Prefs.minEV) private var minEV = Prefs.defaultMinEV

    @State private var checkHome = true
    @State private var checkPrice: Int?
    @State private var showLog = false

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                matchup
                probabilities
                priceCheck
                if !game.drivers.isEmpty { drivers }
            }
            .padding()
            .frame(maxWidth: 760)
            .frame(maxWidth: .infinity)
        }
        .closerScreen()
        .navigationTitle(game.matchup)
        #if os(iOS)
        .navigationBarTitleDisplayMode(.inline)
        #endif
        .safeAreaInset(edge: .bottom) {
            Button {
                showLog = true
            } label: {
                Label("Log bet", systemImage: "plus.circle.fill")
                    .font(.headline)
                    .frame(maxWidth: 360)
                    .padding(.vertical, 6)
            }
            .buttonStyle(.glassProminent)
            .padding()
        }
        .sheet(isPresented: $showLog) {
            LogBetSheet(game: game, isHome: checkHome, price: checkPrice ?? (checkHome ? game.mlHome : game.mlAway),
                        suggestedStake: bankroll * stakeFraction)
        }
        .onAppear {
            let e = Evaluation(game: game, minEV: minEV, kellyMult: kellyMult, maxFrac: maxFrac)
            if e.side == .away { checkHome = false }
        }
    }

    // MARK: - Sections

    private var matchup: some View {
        HStack(spacing: 14) {
            TeamBadge(abbr: game.away.abbr, size: 52)
            VStack(alignment: .leading, spacing: 4) {
                Text("\(game.away.name) at \(game.home.name)").font(.title3.weight(.semibold))
                Text(subtitle)
                    .font(.subheadline)
                    .foregroundStyle(.secondary)
            }
            Spacer()
            TeamBadge(abbr: game.home.abbr, size: 52)
        }
        .glassCard()
    }

    private var probabilities: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text("Win probability").font(.headline)
            HStack {
                Text(game.away.abbr)
                Spacer()
                Text(game.home.abbr)
            }
            .font(.caption.weight(.semibold))
            .foregroundStyle(.secondary)
            ProbabilityBar(pModelHome: game.pModelHome, pMarketHome: game.pMarketHome, height: 14)
            VStack(spacing: 8) {
                row("", game.away.abbr, game.home.abbr, secondary: true)
                probRow("Model (stack)", game.pModelHome, color: .closerModel, bold: true)
                probRow("Market, no vig", game.pMarketHome, color: .closerMarket)
                if let sp = game.pSpreadHome { probRow("From spread + total", sp, color: .closerAccent) }
                if let f = game.pFundamentalsHome { probRow("Ratings only", f, color: .secondary) }
                if let c = game.pChallengerHome { probRow("Challenger", c, color: .secondary) }
                Divider()
                row("Fair price", Odds.text(game.fairMlAway), Odds.text(game.fairMlHome))
                row("Listed (\(game.book))", Odds.text(game.mlAway), Odds.text(game.mlHome))
                HStack {
                    Text("EV at listed")
                    Spacer()
                    evText(game.evAway).frame(width: 76, alignment: .trailing)
                    evText(game.evHome).frame(width: 76, alignment: .trailing)
                }
            }
            .font(.subheadline)
            Text("Vig on this line: \(Fmt.pct(Odds.overround(home: game.mlHome, away: game.mlAway)))")
                .font(.caption).foregroundStyle(.secondary)
        }
        .glassCard()
    }

    private func row(_ label: String, _ away: String, _ home: String, secondary: Bool = false) -> some View {
        HStack {
            Text(label).lineLimit(1)
            Spacer()
            Text(away).monospacedDigit().frame(width: 76, alignment: .trailing)
            Text(home).monospacedDigit().frame(width: 76, alignment: .trailing)
        }
        .font(secondary ? .caption.weight(.semibold) : .subheadline)
        .foregroundStyle(secondary ? Color.secondary : Color.primary)
    }

    private func probRow(_ label: String, _ pHome: Double, color: Color, bold: Bool = false) -> some View {
        HStack {
            Circle().fill(color).frame(width: 8, height: 8)
            Text(label)
            Spacer()
            Text(Fmt.pct(1 - pHome)).monospacedDigit().frame(width: 76, alignment: .trailing)
            Text(Fmt.pct(pHome)).monospacedDigit().frame(width: 76, alignment: .trailing)
        }
        .fontWeight(bold ? .semibold : .regular)
    }

    private var subtitle: String {
        var parts = [game.sport, Fmt.kickoff(game)]
        if let s = game.spreadHome { parts.append(String(format: "home %+.1f", -s)) }
        return parts.joined(separator: " · ")
    }

    private func evText(_ ev: Double) -> some View {
        Text(Fmt.signedPct(ev))
            .monospacedDigit()
            .foregroundStyle(ev > minEV ? Color.closerPositive : (ev < 0 ? Color.secondary : Color.primary))
    }

    // MARK: - Price check (line shopping)

    private var probForCheck: Double { checkHome ? game.pModelHome : 1 - game.pModelHome }
    private var priceForCheck: Int { checkPrice ?? (checkHome ? game.mlHome : game.mlAway) }
    private var checkEV: Double { Odds.ev(probability: probForCheck, american: priceForCheck) }
    private var stakeFraction: Double {
        checkEV > minEV ? min(kellyMult * Odds.kelly(probability: probForCheck, american: priceForCheck), maxFrac) : 0
    }

    private var priceCheck: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("Price check").font(.headline)
            Text("Found a better number at another book? Enter it. The edge lives in the price you get.")
                .font(.caption).foregroundStyle(.secondary)
            Picker("Side", selection: $checkHome) {
                Text(game.away.name).tag(false)
                Text(game.home.name).tag(true)
            }
            .pickerStyle(.segmented)
            .onChange(of: checkHome) { checkPrice = nil }
            HStack {
                Text("Price")
                Spacer()
                TextField(Odds.text(checkHome ? game.mlHome : game.mlAway), value: $checkPrice, format: .number)
                    .multilineTextAlignment(.trailing)
                    .monospacedDigit()
                    .frame(maxWidth: 120)
                    #if os(iOS)
                    .keyboardType(.numbersAndPunctuation)
                    #endif
            }
            HStack(alignment: .firstTextBaseline) {
                VStack(alignment: .leading) {
                    Text("EV").font(.caption).foregroundStyle(.secondary)
                    Text(Fmt.signedPct(checkEV)).font(.title2.weight(.semibold).monospacedDigit())
                        .foregroundStyle(checkEV > minEV ? Color.closerPositive : Color.primary)
                }
                Spacer()
                VStack(alignment: .trailing) {
                    Text("Stake").font(.caption).foregroundStyle(.secondary)
                    Text(stakeFraction > 0 ? Fmt.money(bankroll * stakeFraction) : "Pass")
                        .font(.title2.weight(.semibold).monospacedDigit())
                }
            }
            Text("Break-even price at the model's \(Fmt.pct(probForCheck)): \(Odds.text(Odds.american(fromProbability: probForCheck))). Bet only above \(Odds.text(Odds.american(fromProbability: probForCheck / (1 + minEV)))).")
                .font(.caption).foregroundStyle(.secondary)
        }
        .glassCard(tint: stakeFraction > 0 ? Color.closerAccent : nil)
    }

    private var drivers: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text("Why the model leans").font(.headline)
            ForEach(game.drivers) { d in
                HStack(alignment: .firstTextBaseline) {
                    VStack(alignment: .leading, spacing: 2) {
                        Text(d.label)
                        if !d.detail.isEmpty { Text(d.detail).font(.caption).foregroundStyle(.secondary) }
                    }
                    Spacer()
                    Text(d.value).monospacedDigit().foregroundStyle(.secondary)
                }
            }
        }
        .glassCard()
    }
}
