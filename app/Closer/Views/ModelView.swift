import Charts
import SwiftUI

/// Model health: is the model earning its place next to the market?
struct ModelView: View {
    @Environment(FeedStore.self) private var store
    @State private var sport = "NFL"

    private var h: SportHealth? { store.health?.sports[sport] }

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 14) {
                    Picker("Sport", selection: $sport) {
                        ForEach(store.health.map { $0.sports.keys.sorted() } ?? ["NFL", "NBA"], id: \.self) { Text($0) }
                    }
                    .pickerStyle(.segmented)
                    if let h {
                        verdict(h)
                        leaderboard(h)
                        seasonChart(h)
                        calibrationChart(h)
                        vigChart(h)
                        if let d = h.diffusion { keyNumberChart(d) }
                        bankrollChart(h)
                    } else {
                        ContentUnavailableView("No backtest yet", systemImage: "waveform.path.ecg")
                            .glassCard()
                    }
                }
                .padding()
                .frame(maxWidth: 820)
                .frame(maxWidth: .infinity)
            }
            .closerScreen()
            .navigationTitle("Model")
            .closerToolbar()
        }
    }

    private func verdict(_ h: SportHealth) -> some View {
        let stack = h.models.first { $0.name == "stack" }
        let lastW = h.stackWeights.last
        return VStack(alignment: .leading, spacing: 6) {
            Text("Walk-forward \(String(h.seasons.first ?? 0))–\(String(h.seasons.last ?? 0)) · \(h.games.formatted()) games")
                .font(.caption).foregroundStyle(.secondary)
            if let stack {
                Text(stack.deltaHi < 0 ? "Stack beats the closing line" :
                        (stack.deltaLo > 0 ? "Stack trails the closing line" : "Stack ties the closing line"))
                    .font(.title3.weight(.semibold))
                Text("Log loss vs market \(String(format: "%+.4f", stack.deltaVsMarket)) [\(String(format: "%+.4f", stack.deltaLo)), \(String(format: "%+.4f", stack.deltaHi))]. Average vig \(Fmt.pct(h.avgOverround)).")
                    .font(.subheadline).foregroundStyle(.secondary)
            }
            if let lastW {
                Text("Weight on ratings this season: \(String(format: "%.3f", lastW.kalman)). Near zero means the market already prices what the ratings know.")
                    .font(.caption).foregroundStyle(.secondary)
            }
        }
        .glassCard()
    }

    private func leaderboard(_ h: SportHealth) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            Text("Leaderboard").font(.headline)
            VStack(spacing: 8) {
                HStack {
                    Text("Model"); Spacer()
                    Text("Δ log loss").frame(width: 78, alignment: .trailing)
                    Text("Calib.").frame(width: 52, alignment: .trailing)
                    Text("ROI").frame(width: 56, alignment: .trailing)
                }
                .font(.caption.weight(.semibold)).foregroundStyle(.secondary)
                ForEach(h.models.sorted { $0.deltaVsMarket < $1.deltaVsMarket }) { m in
                    HStack {
                        Text(m.displayName).lineLimit(1).minimumScaleFactor(0.8)
                        Spacer()
                        Text(m.name == "market" ? "—" : String(format: "%+.4f", m.deltaVsMarket))
                            .foregroundStyle(m.deltaHi < 0 ? Color.closerPositive : (m.deltaLo > 0 ? Color.closerNegative : Color.primary))
                            .frame(width: 78, alignment: .trailing)
                        Text(Fmt.pct(m.ece)).frame(width: 52, alignment: .trailing)
                        Text(m.roi.map { Fmt.signedPct($0) } ?? "—").frame(width: 56, alignment: .trailing)
                    }
                    .font(.subheadline.monospacedDigit())
                    .fontWeight(m.name == "stack" ? .semibold : .regular)
                }
            }
            Text("Δ log loss is model minus market; negative is better. Green or red only when the 95% interval excludes zero.")
                .font(.caption2).foregroundStyle(.secondary)
        }
        .glassCard()
    }

    private func seasonChart(_ h: SportHealth) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            Text("Log loss by season").font(.headline)
            Chart {
                ForEach(h.bySeason) { s in
                    LineMark(x: .value("Season", s.season), y: .value("Log loss", s.market), series: .value("Series", "Market"))
                        .foregroundStyle(Color.closerMarket)
                        .lineStyle(StrokeStyle(lineWidth: 2, dash: [4, 3]))
                    LineMark(x: .value("Season", s.season), y: .value("Log loss", s.logLoss), series: .value("Series", "Stack"))
                        .foregroundStyle(Color.closerModel)
                        .symbol(.circle)
                }
            }
            .chartYScale(domain: .automatic(includesZero: false))
            .chartXAxis { AxisMarks(values: .stride(by: 2)) { v in AxisGridLine(); AxisValueLabel { if let i = v.as(Int.self) { Text(String(i)) } } } }
            .frame(height: 200)
            legend([("Stack", .closerModel), ("Market", .closerMarket)])
        }
        .glassCard()
    }

    private func calibrationChart(_ h: SportHealth) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            Text("Calibration").font(.headline)
            Text("When the model says 70%, does the team win 70% of the time? Dots on the diagonal mean yes.")
                .font(.caption).foregroundStyle(.secondary)
            Chart {
                ForEach([0.0, 1.0], id: \.self) { v in
                    LineMark(x: .value("Predicted", v), y: .value("Actual", v), series: .value("Series", "Perfect"))
                        .foregroundStyle(.secondary)
                        .lineStyle(StrokeStyle(lineWidth: 1, dash: [3, 3]))
                }
                ForEach(h.calibration) { b in
                    PointMark(x: .value("Predicted", b.predicted), y: .value("Actual", b.actual))
                        .symbolSize(Double(min(b.n, 2000)) / 6 + 20)
                        .foregroundStyle(Color.closerModel)
                }
            }
            .chartXScale(domain: 0...1)
            .chartYScale(domain: 0...1)
            .chartXAxis { AxisMarks(format: .percent) }
            .chartYAxis { AxisMarks(format: .percent) }
            .frame(height: 240)
        }
        .glassCard()
    }

    private func vigChart(_ h: SportHealth) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            Text("Price is the lever").font(.headline)
            Text("Stack ROI with 95% interval when the same bets are placed at lower vig.")
                .font(.caption).foregroundStyle(.secondary)
            Chart {
                RuleMark(y: .value("Break even", 0.0)).foregroundStyle(.secondary)
                ForEach(h.vigSensitivity) { v in
                    RuleMark(x: .value("Price", v.label), yStart: .value("Low", v.roiLo), yEnd: .value("High", v.roiHi))
                        .lineStyle(StrokeStyle(lineWidth: 2))
                        .foregroundStyle(Color.closerAccent.opacity(0.6))
                    PointMark(x: .value("Price", v.label), y: .value("ROI", v.roi))
                        .foregroundStyle(Color.closerAccent)
                        .annotation(position: .trailing) {
                            Text(Fmt.signedPct(v.roi)).font(.caption2.monospacedDigit())
                        }
                }
            }
            .chartYAxis { AxisMarks(format: .percent) }
            .frame(height: 200)
        }
        .glassCard()
    }

    private func keyNumberChart(_ d: Diffusion) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            Text("Final-margin key numbers").font(.headline)
            Text("How much likelier each final margin is than a smooth random walk predicts. 1.0x = no effect.")
                .font(.caption).foregroundStyle(.secondary)
            Chart {
                RuleMark(y: .value("No effect", 1.0)).foregroundStyle(.secondary)
                ForEach(d.fields) { f in
                    BarMark(x: .value("Margin", String(f.margin)), y: .value("Weight", f.weight))
                        .foregroundStyle(f.weight >= 1 ? Color.closerAccent : Color.closerMarket)
                        .annotation(position: .top) {
                            Text(String(format: "%.1fx", f.weight)).font(.caption2.monospacedDigit())
                        }
                }
            }
            .frame(height: 180)
            Text("Margin width grows with the total as total^\(String(format: "%.2f", d.gamma)); a pure random walk predicts 0.50.")
                .font(.caption2).foregroundStyle(.secondary)
        }
        .glassCard()
    }

    private func bankrollChart(_ h: SportHealth) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            Text("Quarter-Kelly bankroll, backtest").font(.headline)
            Chart(h.bankroll.compactMap { p in p.day.map { DatedValue(date: $0, value: p.value) } }) { p in
                LineMark(x: .value("Date", p.date), y: .value("Bankroll", p.value))
                    .foregroundStyle(Color.closerModel)
            }
            .chartYAxis { AxisMarks { v in AxisGridLine(); AxisValueLabel { if let x = v.as(Double.self) { Text(String(format: "%.2fx", x)) } } } }
            .frame(height: 180)
            Text("Starting bankroll = 1.0x. Bets at actual closing prices, so this is the hardest case.")
                .font(.caption2).foregroundStyle(.secondary)
        }
        .glassCard()
    }

    private func legend(_ items: [(String, Color)]) -> some View {
        HStack(spacing: 14) {
            ForEach(items, id: \.0) { item in
                HStack(spacing: 6) {
                    Circle().fill(item.1).frame(width: 8, height: 8)
                    Text(item.0).font(.caption).foregroundStyle(.secondary)
                }
            }
        }
    }
}

private struct DatedValue: Identifiable {
    let date: Date
    let value: Double
    var id: Date { date }
}
