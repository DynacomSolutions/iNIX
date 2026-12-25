import AppIntents
import SwiftUI

// INIX-342 oracle probe: entity and enum synonyms (TypeDisplayRepresentation and DisplayRepresentation synonyms).
@main struct SSUProbeApp: App { var body: some Scene { WindowGroup { Text("probe") } } }

struct NoteEntity: AppEntity {
    static let typeDisplayRepresentation: TypeDisplayRepresentation = TypeDisplayRepresentation(name: "Note", synonyms: ["Memo", "Jotting"])
    static let defaultQuery = NoteQuery()
    var id: String
    var displayRepresentation: DisplayRepresentation { DisplayRepresentation(title: "\(id)") }
}

struct NoteQuery: EntityQuery {
    func entities(for identifiers: [String]) async throws -> [NoteEntity] { identifiers.map { NoteEntity(id: $0) } }
    func suggestedEntities() async throws -> [NoteEntity] { [] }
}

enum NoteKind: String, AppEnum {
    case text, checklist, drawing
    static let typeDisplayRepresentation: TypeDisplayRepresentation = TypeDisplayRepresentation(name: "Note Kind", synonyms: ["Note Type", "Note Style"])
    static let caseDisplayRepresentations: [NoteKind: DisplayRepresentation] = [
        .text: DisplayRepresentation(title: "Text", synonyms: ["Plain", "Prose"]),
        .checklist: DisplayRepresentation(title: "Checklist", subtitle: "Items", synonyms: ["Todo list"]),
        .drawing: "Drawing"]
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
        AppShortcut(intent: ShowNoteIntent(), phrases: ["Show \(\.$note) in \(.applicationName)"], shortTitle: "Show note", systemImageName: "doc")
        AppShortcut(intent: NewNoteIntent(), phrases: ["Create a \(\.$kind) note in \(.applicationName)"], shortTitle: "New note", systemImageName: "plus")
    }
}
