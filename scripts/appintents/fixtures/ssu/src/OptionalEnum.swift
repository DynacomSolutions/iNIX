import AppIntents
import SwiftUI

// INIX-342 oracle probe: an optional enum parameter in the phrase.
@main struct SSUProbeApp: App { var body: some Scene { WindowGroup { Text("probe") } } }

enum NoteKind: String, AppEnum {
    case text, checklist
    static let typeDisplayRepresentation: TypeDisplayRepresentation = "Note Kind"
    static let caseDisplayRepresentations: [NoteKind: DisplayRepresentation] = [.text: "Text", .checklist: "Checklist"]
}

struct NewNoteIntent: AppIntent {
    static let title: LocalizedStringResource = "New note"
    @Parameter(title: "Kind") var kind: NoteKind?
    func perform() async throws -> some IntentResult { .result() }
}

struct ProbeShortcuts: AppShortcutsProvider {
    static var appShortcuts: [AppShortcut] {
        AppShortcut(intent: NewNoteIntent(), phrases: ["Create a \(\.$kind) note in \(.applicationName)"], shortTitle: "New note", systemImageName: "plus")
    }
}
