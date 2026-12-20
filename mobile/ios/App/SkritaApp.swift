import SwiftUI

@main
struct SkritaApp: App {
    @StateObject private var library = LibraryModel()
    var body: some Scene {
        WindowGroup {
            RootView().tint(.trailAccent)
                .environmentObject(library).task { await library.start() }
        }
    }
}
