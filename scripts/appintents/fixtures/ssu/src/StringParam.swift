import AppIntents
import SwiftUI

// INIX-342 oracle probe: a String parameter in a phrase.
@main struct SSUProbeApp: App { var body: some Scene { WindowGroup { Text("probe") } } }

struct SearchIntent: AppIntent {
    static let title: LocalizedStringResource = "Search"
    @Parameter(title: "Text") var text: String
    func perform() async throws -> some IntentResult { .result() }
}

struct ProbeShortcuts: AppShortcutsProvider {
    static var appShortcuts: [AppShortcut] {
        AppShortcut(intent: SearchIntent(), phrases: ["Search \(\.$text) in \(.applicationName)"], shortTitle: "Search", systemImageName: "magnifyingglass")
    }
}
