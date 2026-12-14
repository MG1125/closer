import SwiftUI

/// Kalman power ratings: points better than an average team on a neutral field, with ±1 sd.
struct RatingsView: View {
    @Environment(FeedStore.self) private var store
    @State private var sport = "NFL"

    private var table: RatingsTable? { store.slate?.ratings[sport] }

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 12) {
                    Picker("Sport", selection: $sport) {
                        ForEach(store.slate.map { $0.ratings.keys.sorted() } ?? ["NFL", "NBA"], id: \.self) { Text($0) }
                    }
                    .pickerStyle(.segmented)
                    if let table {
                        Text("As of \(table.asOf) · home edge \(String(format: "%+.1f", table.homeEdgePts)) pts")
                            .font(.caption).foregroundStyle(.secondary)
                        let span = max(table.teams.map { abs($0.rating) + $0.sd }.max() ?? 10, 1)
                        VStack(spacing: 6) {
                            ForEach(Array(table.teams.enumerated()), id: \.element.id) { i, t in
                                RatingRow(rank: i + 1, team: t, span: span)
                            }
                        }
                        .glassCard(padding: 12)
                    }
                }
                .padding()
                .frame(maxWidth: 820)
                .frame(maxWidth: .infinity)
            }
            .closerScreen()
            .navigationTitle("Ratings")
            .closerToolbar()
        }
    }
}

private struct RatingRow: View {
    let rank: Int
    let team: TeamRating
    let span: Double

    var body: some View {
        HStack(spacing: 10) {
            Text("\(rank)").font(.caption.monospacedDigit()).foregroundStyle(.secondary).frame(width: 22, alignment: .trailing)
            Text(team.abbr).font(.subheadline.weight(.semibold)).frame(width: 44, alignment: .leading)
            GeometryReader { geo in
                let w = geo.size.width, mid = w / 2
                let x = { (v: Double) in mid + CGFloat(v / span) * mid }
                ZStack(alignment: .leading) {
                    Rectangle().fill(.white.opacity(0.15)).frame(width: 1).offset(x: mid)
                    Capsule().fill(Color.white.opacity(0.18))
                        .frame(width: max(x(team.rating + team.sd) - x(team.rating - team.sd), 2), height: 4)
                        .offset(x: x(team.rating - team.sd))
                    Circle().fill(team.rating >= 0 ? Color.closerModel : Color.closerAccent)
                        .frame(width: 9, height: 9)
                        .offset(x: x(team.rating) - 4.5)
                }
                .frame(height: geo.size.height)
            }
            .frame(height: 14)
            Text(String(format: "%+.1f", team.rating)).font(.caption.monospacedDigit()).frame(width: 44, alignment: .trailing)
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("\(rank). \(team.name), \(String(format: "%+.1f", team.rating)) points, plus or minus \(String(format: "%.1f", team.sd))")
    }
}
