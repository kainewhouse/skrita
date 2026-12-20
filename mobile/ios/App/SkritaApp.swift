import SwiftUI

@main
struct SkritaApp: App {
    @StateObject private var library = LibraryModel()
    @Environment(\.scenePhase) private var phase
    var body: some Scene {
        WindowGroup {
            RootView().tint(.trailAccent)
                .environmentObject(library).task { await library.start() }
                .onChange(of: phase) { _, newPhase in
                    guard newPhase == .active, !library.isDemo,
                          let saved = library.snapshot?.savedAt, -saved.timeIntervalSinceNow > 300 else { return }
                    Task { await library.refresh() }
                }
        }
    }
}
