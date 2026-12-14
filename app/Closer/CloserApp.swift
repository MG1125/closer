import SwiftData
import SwiftUI

@main
struct CloserApp: App {
    @State private var store = FeedStore()

    var body: some Scene {
        WindowGroup {
            RootView()
                .environment(store)
                .task { await store.refresh() }
        }
        .modelContainer(for: Bet.self)
        #if os(macOS)
        .defaultSize(width: 1180, height: 800)
        .commands {
            CommandGroup(after: .toolbar) {
                Button("Refresh Feed") { Task { await store.refresh() } }
                    .keyboardShortcut("r")
            }
        }
        #endif

        #if os(macOS)
        Settings {
            SettingsView()
                .environment(store)
                .frame(width: 480, height: 420)
        }
        #endif
    }
}

enum AppTab: Hashable {
    case slate, bets, model, ratings
}

struct RootView: View {
    @State private var tab: AppTab = .slate

    var body: some View {
        TabView(selection: $tab) {
            Tab("Slate", systemImage: "list.bullet.rectangle.portrait", value: AppTab.slate) { SlateView() }
            Tab("Bets", systemImage: "tray.full", value: AppTab.bets) { BetsView() }
            Tab("Model", systemImage: "waveform.path.ecg", value: AppTab.model) { ModelView() }
            Tab("Ratings", systemImage: "chart.bar.xaxis", value: AppTab.ratings) { RatingsView() }
        }
        .tabViewStyle(.sidebarAdaptable)
        #if os(iOS)
        .tabBarMinimizeBehavior(.onScrollDown)
        #endif
        .tint(Color.closerAccent)
        .preferredColorScheme(.dark)
    }
}

/// Toolbar shared by every tab: refresh everywhere, settings sheet on iPhone/iPad
/// (the Mac uses the standard Settings window, Cmd-comma).
struct CloserToolbar: ViewModifier {
    @Environment(FeedStore.self) private var store
    @State private var showSettings = false

    func body(content: Content) -> some View {
        content
            .toolbar {
                ToolbarItem(placement: .primaryAction) {
                    Button {
                        Task { await store.refresh() }
                    } label: {
                        Label("Refresh", systemImage: "arrow.clockwise")
                    }
                    .disabled(store.phase == .loading)
                }
                #if os(iOS)
                ToolbarItem(placement: .topBarLeading) {
                    Button { showSettings = true } label: { Label("Settings", systemImage: "gearshape") }
                }
                #endif
            }
            #if os(iOS)
            .sheet(isPresented: $showSettings) {
                NavigationStack { SettingsView() }
                    .presentationDetents([.medium, .large])
            }
            #endif
    }
}

extension View {
    func closerToolbar() -> some View { modifier(CloserToolbar()) }
}
