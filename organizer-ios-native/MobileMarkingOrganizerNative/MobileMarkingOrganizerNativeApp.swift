import SwiftUI

@main
struct MobileMarkingOrganizerNativeApp: App {
    @StateObject private var store = OrganizerStore()

    var body: some Scene {
        WindowGroup {
            OrganizerRootView()
                .environmentObject(store)
                .preferredColorScheme(.light)
        }
    }
}
