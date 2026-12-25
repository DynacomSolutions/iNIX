import AppIntents
import SwiftUI

// INIX-342 oracle probe: an optional entity parameter in the phrase.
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

struct ShowNoteIntent: AppIntent {
    static let title: LocalizedStringResource = "Show note"
    @Parameter(title: "Note") var note: NoteEntity?
    func perform() async throws -> some IntentResult { .result() }
}

struct ProbeShortcuts: AppShortcutsProvider {
    static var appShortcuts: [AppShortcut] {
        AppShortcut(intent: ShowNoteIntent(), phrases: ["Show \(\.$note) in \(.applicationName)"], shortTitle: "Show note", systemImageName: "doc")
    }
}
