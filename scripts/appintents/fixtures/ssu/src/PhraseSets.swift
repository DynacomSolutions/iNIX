import AppIntents
import SwiftUI

// INIX-342 oracle probe: ten phrases per shortcut with the app name in each position, punctuation and parameters.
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
        AppShortcut(intent: OpenNotesIntent(), phrases: ["Open notes in \(.applicationName)", "\(.applicationName) open notes", "In \(.applicationName) open notes", "Open my notes with \(.applicationName)", "What's in my notes in \(.applicationName)?", "Show me my notes using \(.applicationName)", "Notes, \(.applicationName)", "Go to notes in \(.applicationName)", "Launch \(.applicationName)", "Start \(.applicationName) notes"], shortTitle: "Open notes", systemImageName: "note.text")
        AppShortcut(intent: ShowNoteIntent(), phrases: ["\(.applicationName) show \(\.$note)", "Show \(\.$note) in \(.applicationName)", "Open \(\.$note) with \(.applicationName)", "Find \(\.$note) in \(.applicationName)"], shortTitle: "Show note", systemImageName: "doc")
    }
}
