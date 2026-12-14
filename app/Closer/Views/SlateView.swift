import SwiftUI

struct SlateView: View {
    @Environment(FeedStore.self) private var store
    @AppStorage(Prefs.minEV) private var minEV = Prefs.defaultMinEV
    @AppStorage(Prefs.kellyMult) private var kellyMult = Prefs.defaultKelly
    @AppStorage(Prefs.maxFrac) private var maxFrac = Prefs.defaultMaxFrac
    @AppStorage(Prefs.bankroll) private var bankroll = Prefs.defaultBankroll
    @State private var sport: String? = nil
    @State private var edgesOnly = false

    private var games: [GameLine] {
        store.games(sport: sport).filter { !edgesOnly || evaluate($0).side != nil }
    }

    private func evaluate(_ g: GameLine) -> Evaluation {
        Evaluation(game: g, minEV: minEV, kellyMult: kellyMult, maxFrac: maxFrac)
    }

    private struct DayGroup: Identifiable {
        let date: Date
        let games: [GameLine]
        var id: Date { date }
    }

    private var days: [DayGroup] {
        let cal = Calendar.current
        let grouped = Dictionary(grouping: games) { cal.startOfDay(for: $0.startDate ?? .distantFuture) }
        return grouped.keys.sorted().map { DayGroup(date: $0, games: (grouped[$0] ?? []).sorted { $0.start < $1.start }) }
    }

    var body: some View {
        NavigationStack {
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 14) {
                    header
                    if games.isEmpty {
                        ContentUnavailableView(edgesOnly ? "No edges" : "No games",
                                               systemImage: "sportscourt",
                                               description: Text(edgesOnly
                                                   ? "Nothing clears your \(Fmt.pct(minEV, digits: 0)) EV bar at listed prices. Passing is a position."
                                                   : "The feed has no upcoming games for this filter."))
                            .glassCard()
                    }
                    ForEach(days) { day in
                        Text(day.date.formatted(.dateTime.weekday(.wide).month().day()))
                            .font(.subheadline.weight(.semibold))
                            .foregroundStyle(.secondary)
                            .padding(.top, 8)
                        ForEach(day.games) { g in
                            NavigationLink(value: g) {
                                GameCard(game: g, eval: evaluate(g), bankroll: bankroll)
                            }
                            .buttonStyle(.plain)
                        }
                    }
                }
                .padding()
                .frame(maxWidth: 820)
                .frame(maxWidth: .infinity)
            }
            .closerScreen()
            .navigationTitle("Slate")
            .navigationDestination(for: GameLine.self) { GameDetailView(game: $0) }
            .refreshable { await store.refresh() }
            .closerToolbar()
        }
    }

    private var header: some View {
        let all = store.games(sport: sport)
        let edges = all.filter { evaluate($0).side != nil }.count
        return VStack(alignment: .leading, spacing: 12) {
            GlassEffectContainer(spacing: 12) {
                HStack(spacing: 8) {
                    filterChip("All", selected: sport == nil) { sport = nil }
                    ForEach(store.sports, id: \.self) { s in
                        filterChip(s, selected: sport == s) { sport = s }
                    }
                    Spacer()
                    filterChip(edgesOnly ? "Edges only" : "All lines", selected: edgesOnly) { edgesOnly.toggle() }
                }
            }
            HStack(alignment: .firstTextBaseline) {
                VStack(alignment: .leading, spacing: 2) {
                    Text("\(edges) of \(all.count) games clear \(Fmt.pct(minEV, digits: 0)) EV")
                        .font(.headline)
                    Text("\(store.source) · stack model · quarter Kelly on \(Fmt.money(bankroll))")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }
                Spacer()
                if case .failed(let msg) = store.phase {
                    Pill(text: "Offline", tint: Color.closerNegative).help(msg)
                }
            }
            .glassCard()
        }
    }

    @ViewBuilder
    private func filterChip(_ title: String, selected: Bool, action: @escaping () -> Void) -> some View {
        if selected {
            Button(title, action: action)
                .font(.subheadline.weight(.semibold))
                .buttonStyle(.glassProminent)
        } else {
            Button(title, action: action)
                .font(.subheadline.weight(.semibold))
                .buttonStyle(.glass)
        }
    }
}

struct GameCard: View {
    let game: GameLine
    let eval: Evaluation
    let bankroll: Double

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack {
                Text(game.sport).font(.caption2.weight(.bold)).foregroundStyle(.secondary)
                Text(Fmt.kickoff(game)).font(.caption).foregroundStyle(.secondary)
                Spacer()
                if let side = eval.side, let price = eval.price {
                    Pill(text: "\(side == .home ? game.home.abbr : game.away.abbr) \(Odds.text(price)) · EV \(Fmt.signedPct(eval.ev))",
                         tint: Color.closerAccent)
                } else {
                    Pill(text: "Pass")
                }
            }
            HStack(spacing: 12) {
                teamColumn(game.away, ml: game.mlAway, p: 1 - game.pModelHome, alignment: .leading)
                Spacer()
                Text("@").font(.caption).foregroundStyle(.tertiary)
                Spacer()
                teamColumn(game.home, ml: game.mlHome, p: game.pModelHome, alignment: .trailing)
            }
            ProbabilityBar(pModelHome: game.pModelHome, pMarketHome: game.pMarketHome)
            HStack {
                Text("Model vs market: \(Fmt.signedPct(game.pModelHome - game.pMarketHome)) home")
                Spacer()
                if eval.side != nil {
                    Text("Stake \(Fmt.money(bankroll * eval.stakeFraction))").foregroundStyle(Color.closerAccent)
                }
            }
            .font(.caption.monospacedDigit())
            .foregroundStyle(.secondary)
        }
        .glassCard(tint: eval.side != nil ? Color.closerAccent : nil)
        .contentShape(.rect)
    }

    private func teamColumn(_ t: Team, ml: Int, p: Double, alignment: HorizontalAlignment) -> some View {
        HStack(spacing: 10) {
            if alignment == .leading { TeamBadge(abbr: t.abbr) }
            VStack(alignment: alignment, spacing: 2) {
                Text(t.name).font(.headline)
                Text("\(Odds.text(ml)) · \(Fmt.pct(p, digits: 0))")
                    .font(.subheadline.monospacedDigit())
                    .foregroundStyle(.secondary)
            }
            if alignment == .trailing { TeamBadge(abbr: t.abbr) }
        }
    }
}
