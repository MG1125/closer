import SwiftData
import SwiftUI

struct BetsView: View {
    @Query(sort: \Bet.placedAt, order: .reverse) private var bets: [Bet]
    @Environment(\.modelContext) private var context
    @State private var closingFor: Bet?
    @State private var closingText = ""

    private var settled: [Bet] { bets.filter { $0.result != .open } }
    private var staked: Double { settled.filter { $0.result != .push }.reduce(0) { $0 + $1.stake } }
    private var profit: Double { settled.reduce(0) { $0 + $1.profit } }
    private var clvs: [Double] { bets.compactMap(\.clv) }

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 14) {
                    summary
                    if bets.isEmpty {
                        ContentUnavailableView("No bets logged", systemImage: "tray",
                                               description: Text("Log a bet from any game. Add the closing price after kickoff to track CLV, the fastest signal of real edge."))
                            .glassCard()
                    }
                    ForEach(bets) { bet in
                        BetRow(bet: bet)
                            .contextMenu { menu(for: bet) }
                    }
                }
                .padding()
                .frame(maxWidth: 820)
                .frame(maxWidth: .infinity)
            }
            .closerScreen()
            .navigationTitle("Bets")
            .closerToolbar()
            .alert("Closing price", isPresented: Binding(get: { closingFor != nil }, set: { if !$0 { closingFor = nil } })) {
                TextField("e.g. -120", text: $closingText)
                Button("Save") {
                    if let b = closingFor, let v = Int(closingText.trimmingCharacters(in: .whitespaces)), abs(v) >= 100 {
                        b.closingPrice = v
                    }
                    closingFor = nil
                }
                Button("Cancel", role: .cancel) { closingFor = nil }
            } message: {
                Text("The last price for your side before kickoff.")
            }
        }
    }

    private var summary: some View {
        let won = settled.filter { $0.result == .won }.count
        let lost = settled.filter { $0.result == .lost }.count
        let push = settled.filter { $0.result == .push }.count
        let avgCLV = clvs.isEmpty ? nil : clvs.reduce(0, +) / Double(clvs.count)
        let beatClose = clvs.isEmpty ? nil : Double(clvs.filter { $0 > 0 }.count) / Double(clvs.count)
        return GlassEffectContainer(spacing: 12) {
            Grid(horizontalSpacing: 12, verticalSpacing: 12) {
                GridRow {
                    stat("Record", "\(won)-\(lost)-\(push)")
                    stat("Profit", Fmt.money(profit), color: profit >= 0 ? .closerPositive : .closerNegative)
                }
                GridRow {
                    stat("ROI", staked > 0 ? Fmt.signedPct(profit / staked) : "—")
                    stat("Avg CLV", avgCLV.map { Fmt.signedPct($0) } ?? "—",
                         sub: beatClose.map { "beat close \(Fmt.pct($0, digits: 0))" },
                         color: (avgCLV ?? 0) > 0 ? .closerPositive : .primary)
                }
            }
        }
    }

    private func stat(_ title: String, _ value: String, sub: String? = nil, color: Color = .primary) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(title).font(.caption).foregroundStyle(.secondary)
            Text(value).font(.title2.weight(.semibold).monospacedDigit()).foregroundStyle(color)
            if let sub { Text(sub).font(.caption2).foregroundStyle(.secondary) }
        }
        .glassCard()
    }

    @ViewBuilder
    private func menu(for bet: Bet) -> some View {
        ForEach(BetResult.allCases, id: \.self) { r in
            Button(r.label) { bet.result = r }
        }
        Divider()
        Button("Set closing price…") {
            closingText = bet.closingPrice.map(String.init) ?? ""
            closingFor = bet
        }
        Button("Delete", role: .destructive) { context.delete(bet) }
    }
}

struct BetRow: View {
    let bet: Bet

    var body: some View {
        HStack(alignment: .center, spacing: 12) {
            TeamBadge(abbr: bet.pickTeam, size: 40)
            VStack(alignment: .leading, spacing: 3) {
                Text("\(bet.pickTeam) \(Odds.text(bet.price))").font(.headline.monospacedDigit())
                Text("\(bet.sport) · \(bet.matchup) · \(bet.book)")
                    .font(.caption).foregroundStyle(.secondary)
                Text("Model \(Fmt.pct(bet.modelProbability)) · EV \(Fmt.signedPct(bet.expectedValue))")
                    .font(.caption.monospacedDigit()).foregroundStyle(.secondary)
            }
            Spacer()
            VStack(alignment: .trailing, spacing: 4) {
                Pill(text: bet.result == .open ? Fmt.money(bet.stake) : Fmt.money(bet.profit),
                     tint: bet.result == .won ? Color.closerPositive : (bet.result == .lost ? Color.closerNegative : nil))
                if let clv = bet.clv {
                    Text("CLV \(Fmt.signedPct(clv))")
                        .font(.caption.monospacedDigit())
                        .foregroundStyle(clv > 0 ? Color.closerPositive : Color.secondary)
                }
            }
        }
        .glassCard()
    }
}
