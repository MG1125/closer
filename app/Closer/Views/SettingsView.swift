import SwiftUI

struct SettingsView: View {
    @Environment(FeedStore.self) private var store
    @Environment(\.dismiss) private var dismiss
    @AppStorage(Prefs.feedURL) private var feedURL = ""
    @AppStorage(Prefs.bankroll) private var bankroll = Prefs.defaultBankroll
    @AppStorage(Prefs.kellyMult) private var kellyMult = Prefs.defaultKelly
    @AppStorage(Prefs.minEV) private var minEV = Prefs.defaultMinEV
    @AppStorage(Prefs.maxFrac) private var maxFrac = Prefs.defaultMaxFrac

    var body: some View {
        Form {
            Section {
                TextField("https://you.github.io/closer-feed", text: $feedURL)
                    .autocorrectionDisabled()
                    #if os(iOS)
                    .textInputAutocapitalization(.never)
                    .keyboardType(.URL)
                    #endif
                LabeledContent("Source", value: store.source)
                if let g = store.slate?.generatedAt { LabeledContent("Generated", value: g) }
                Button("Refresh now") { Task { await store.refresh() } }
            } header: {
                Text("Feed")
            } footer: {
                Text("Folder that serves slate.json and health.json. Leave empty to use the sample feed.")
            }

            Section {
                LabeledContent("Bankroll") {
                    TextField("Bankroll", value: $bankroll, format: .currency(code: "USD"))
                        .multilineTextAlignment(.trailing)
                }
                slider("Kelly fraction", value: $kellyMult, range: 0.1...1.0, step: 0.05, text: String(format: "%.2fx", kellyMult))
                slider("Minimum EV", value: $minEV, range: 0.0...0.10, step: 0.005, text: Fmt.pct(minEV))
                slider("Max stake per game", value: $maxFrac, range: 0.005...0.10, step: 0.005, text: Fmt.pct(maxFrac))
            } header: {
                Text("Staking")
            } footer: {
                Text("Quarter Kelly, 2% EV and a 3% cap are the backtested defaults. Raising the Kelly fraction grows variance much faster than growth.")
            }

            Section("About") {
                Text("Closer prices NFL and NBA moneylines with a market-anchored model. It is a decision tool, not a guarantee. Bet only what you can afford to lose. Problem gambling help: 1-800-GAMBLER.")
                    .font(.footnote)
                    .foregroundStyle(.secondary)
            }
        }
        .formStyle(.grouped)
        .scrollContentBackground(.hidden)
        .background { CloserBackground() }
        .navigationTitle("Settings")
        #if os(iOS)
        .toolbar { ToolbarItem(placement: .confirmationAction) { Button("Done") { dismiss() } } }
        #endif
    }

    private func slider(_ title: String, value: Binding<Double>, range: ClosedRange<Double>, step: Double, text: String) -> some View {
        VStack(alignment: .leading) {
            HStack {
                Text(title)
                Spacer()
                Text(text).monospacedDigit().foregroundStyle(.secondary)
            }
            Slider(value: value, in: range, step: step)
        }
    }
}
