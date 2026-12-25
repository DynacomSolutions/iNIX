import AppIntents
import SwiftUI

// INIX-203 oracle probe: App Shortcuts with an application-name phrase, an entity phrase and an enum phrase.
@main struct SSUProbeApp: App { var body: some Scene { WindowGroup { Text("probe") } } }

enum NoteKind: String, AppEnum {
    case text, checklist
    static let typeDisplayRepresentation: TypeDisplayRepresentation = "Note Kind"
    static let caseDisplayRepresentations: [NoteKind: DisplayRepresentation] = [.text: "Text", .checklist: "Checklist"]
}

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

struct NewNoteIntent: AppIntent {
    static let title: LocalizedStringResource = "New note"
    @Parameter(title: "Kind") var kind: NoteKind
    func perform() async throws -> some IntentResult { .result() }
}

struct ProbeShortcuts: AppShortcutsProvider {
    static var appShortcuts: [AppShortcut] {
        AppShortcut(intent: OpenNotesIntent(), phrases: ["Open notes in \(.applicationName)", "Show my notes in \(.applicationName)"], shortTitle: "Open notes", systemImageName: "note.text")
        AppShortcut(intent: ShowNoteIntent(), phrases: ["Show \(\.$note) in \(.applicationName)"], shortTitle: "Show note", systemImageName: "doc")
        AppShortcut(intent: NewNoteIntent(), phrases: ["Create a \(\.$kind) note in \(.applicationName)"], shortTitle: "New note", systemImageName: "plus")
    }
}
