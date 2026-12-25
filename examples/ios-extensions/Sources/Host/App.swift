import ActivityKit
import AppIntents
import SwiftUI
import IOSExtShared

struct OpenProbeIntent: AppIntent {
    static let title: LocalizedStringResource = "Open probe"
    func perform() async throws -> some IntentResult { .result() }
}

struct ProbeShortcuts: AppShortcutsProvider {
    static var appShortcuts: [AppShortcut] {
        AppShortcut(intent: OpenProbeIntent(), phrases: ["Open probe in \(.applicationName)"], shortTitle: "Open probe", systemImageName: "bolt")
    }
}

@main
struct HostApp: App {
    var body: some Scene {
        WindowGroup {
            Button("Start Live Activity") {
                AppGroupStore().write("started")
                _ = try? Activity<ProbeAttributes>.request(attributes: ProbeAttributes(title: "probe"), content: .init(state: .init(progress: 0), staleDate: nil))
            }
        }
    }
}
