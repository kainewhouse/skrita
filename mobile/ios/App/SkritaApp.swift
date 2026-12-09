import SwiftUI

@main
struct SkritaApp: App {
    @StateObject private var library = LibraryModel()
    var body: some Scene {
        WindowGroup {
            RootView().tint(Color(red: 0.13, green: 0.59, blue: 0.36))
                .environmentObject(library).task { await library.start() }
        }
    }
}
