import SwiftUI

@main
struct NotStravaApp: App {
    @StateObject private var library = LibraryModel()
    var body: some Scene {
        WindowGroup {
            RootView().environmentObject(library).task { await library.start() }
        }
    }
}
