import AppIntents
import SwiftUI

// INIX-342 oracle probe: the same intent in two App Shortcuts with different phrase sets.
@main struct SSUProbeApp: App { var body: some Scene { WindowGroup { Text("probe") } } }

struct NoteEntity: AppEntity {
    static let typeDisplayRepresentation: TypeDisplayRepresentation = "Note"
    static let defaultQuery = NoteQuery()
    var id: String
    var displayRepresentation: DisplayRepresentation { DisplayRepresentation(title: "\(id)") }
}

struct NoteQuery: EntityQuery {
    func entities(for identifiers: [String]) async throws -> [NoteEntity] { identifiers.map { NoteEntity(id: $0) } }
    func suggestedEntities() async throws -> [NoteEntity] { [] }
}

struct OpenNotesIntent: AppIntent {
    static let title: LocalizedStringResource = "Open notes"
    func perform() async throws -> some IntentResult { .result() }
}

struct ShowNoteIntent: AppIntent {
    static let title: LocalizedStringResource = "Show note"
    @Parameter(title: "Note") var note: NoteEntity
    func perform() async throws -> some IntentResult { .result() }
}

struct ProbeShortcuts: AppShortcutsProvider {
    static var appShortcuts: [AppShortcut] {
        AppShortcut(intent: OpenNotesIntent(), phrases: ["Open notes in \(.applicationName)"], shortTitle: "Open notes", systemImageName: "note.text")
        AppShortcut(intent: ShowNoteIntent(), phrases: ["Show \(\.$note) in \(.applicationName)"], shortTitle: "Show note", systemImageName: "doc")
        AppShortcut(intent: OpenNotesIntent(), phrases: ["Read notes in \(.applicationName)", "Browse notes in \(.applicationName)"], shortTitle: "Read notes", systemImageName: "book")
    }
}
