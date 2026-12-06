import SwiftUI
import HomeBuddyCore
#if os(macOS)
import AppKit
#endif

@main
struct HomeBuddyApp: App {
    @StateObject private var store = HomeStore()
    #if os(macOS)
    @NSApplicationDelegateAdaptor(MacDelegate.self) private var delegate
    #endif
    var body: some Scene {
        WindowGroup {
            RootView().environmentObject(store)
                .frame(minWidth: 340, minHeight: 540)
                .tint(Buddy.ink)
                .task { await store.start() }
        }
        #if os(macOS)
        .defaultSize(width: 1120, height: 780)
        .commands { CommandGroup(replacing: .newItem) {} }
        #endif
    }
}

#if os(macOS)
final class MacDelegate: NSObject, NSApplicationDelegate {
    func applicationDidFinishLaunching(_ notification: Notification) {
        NSApplication.shared.setActivationPolicy(.regular)
        NSApplication.shared.activate(ignoringOtherApps: true)
    }
    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }
}
#endif
