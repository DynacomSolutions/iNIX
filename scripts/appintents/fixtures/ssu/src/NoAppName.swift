import AppIntents
import SwiftUI

// INIX-342 oracle probe: a phrase without the application name.
@main struct SSUProbeApp: App { var body: some Scene { WindowGroup { Text("probe") } } }

struct OpenNotesIntent: AppIntent {
    static let title: LocalizedStringResource = "Open notes"
    func perform() async throws -> some IntentResult { .result() }
}

struct ProbeShortcuts: AppShortcutsProvider {
    static var appShortcuts: [AppShortcut] {
        AppShortcut(intent: OpenNotesIntent(), phrases: ["Open notes"], shortTitle: "Open notes", systemImageName: "note.text")
    }
}
