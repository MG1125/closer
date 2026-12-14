import Foundation
import Observation

enum Prefs {
    static let feedURL = "feedURL"          // base URL that serves slate.json + health.json
    static let bankroll = "bankroll"
    static let kellyMult = "kellyMult"
    static let minEV = "minEV"
    static let maxFrac = "maxFrac"

    static let defaultBankroll = 1000.0
    static let defaultKelly = 0.25
    static let defaultMinEV = 0.02
    static let defaultMaxFrac = 0.03
}

/// Loads the engine's static JSON feed. Order of preference:
/// configured URL → last good copy on disk → sample bundled with the app.
@MainActor
@Observable
final class FeedStore {
    enum Phase: Equatable { case idle, loading, loaded, failed(String) }

    private(set) var slate: Slate?
    private(set) var health: Health?
    private(set) var phase: Phase = .idle
    private(set) var source = "Sample feed"

    func refresh() async {
        phase = .loading
        let base = UserDefaults.standard.string(forKey: Prefs.feedURL)?.trimmingCharacters(in: .whitespaces) ?? ""
        if !base.isEmpty, let url = URL(string: base) {
            do {
                async let s = Self.fetch(url.appending(path: "slate.json"))
                async let h = Self.fetch(url.appending(path: "health.json"))
                let (slateData, healthData) = try await (s, h)
                let d = Self.decoder
                slate = try d.decode(Slate.self, from: slateData)
                health = try d.decode(Health.self, from: healthData)
                source = url.host() ?? base
                phase = .loaded
                // Cache the raw bytes, not a re-encode, so the file stays identical to the engine's output.
                try? slateData.write(to: cacheURL("slate.json"))
                try? healthData.write(to: cacheURL("health.json"))
                return
            } catch {
                phase = .failed(error.localizedDescription)
            }
        }
        loadOffline()
    }

    // MARK: - Loading

    nonisolated static func fetch(_ url: URL) async throws -> Data {
        var req = URLRequest(url: url)
        req.cachePolicy = .reloadIgnoringLocalCacheData
        req.timeoutInterval = 15
        let (data, resp) = try await URLSession.shared.data(for: req)
        if let http = resp as? HTTPURLResponse, !(200..<300).contains(http.statusCode) {
            throw URLError(.badServerResponse)
        }
        return data
    }

    nonisolated static var decoder: JSONDecoder {
        let d = JSONDecoder()
        d.keyDecodingStrategy = .convertFromSnakeCase
        return d
    }

    private func loadOffline() {
        let d = Self.decoder
        if let s = try? Data(contentsOf: cacheURL("slate.json")), let h = try? Data(contentsOf: cacheURL("health.json")),
           let slate = try? d.decode(Slate.self, from: s), let health = try? d.decode(Health.self, from: h) {
            self.slate = slate
            self.health = health
            source = "Cached feed"
        } else if let s = Bundle.main.url(forResource: "slate", withExtension: "json"),
                  let h = Bundle.main.url(forResource: "health", withExtension: "json"),
                  let sd = try? Data(contentsOf: s), let hd = try? Data(contentsOf: h) {
            slate = try? d.decode(Slate.self, from: sd)
            health = try? d.decode(Health.self, from: hd)
            source = "Sample feed"
        }
        if case .failed = phase { return }
        phase = slate == nil ? .failed("No feed available") : .loaded
    }

    private func cacheURL(_ name: String) -> URL {
        let dir = URL.applicationSupportDirectory.appending(path: "Closer", directoryHint: .isDirectory)
        try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        return dir.appending(path: name)
    }

    // MARK: - Convenience

    func games(sport: String?) -> [GameLine] {
        (slate?.games ?? []).filter { sport == nil || $0.sport == sport }
    }

    var sports: [String] {
        var all = Set((slate?.games ?? []).map(\.sport))
        all.formUnion(slate.map { Array($0.ratings.keys) } ?? [])
        all.formUnion(health.map { Array($0.sports.keys) } ?? [])
        return all.sorted()
    }
}
