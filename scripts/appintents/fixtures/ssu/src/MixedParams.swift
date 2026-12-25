import AppIntents
import SwiftUI

// INIX-342 oracle probe: one shortcut whose phrases use different parameters (one each), and one with none.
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

enum NoteKind: String, AppEnum {
    case text, checklist
    static let typeDisplayRepresentation: TypeDisplayRepresentation = "Note Kind"
    static let caseDisplayRepresentations: [NoteKind: DisplayRepresentation] = [.text: "Text", .checklist: "Checklist"]
}

struct AddIntent: AppIntent {
    static let title: LocalizedStringResource = "Add"
    @Parameter(title: "Note") var note: NoteEntity
    @Parameter(title: "Kind") var kind: NoteKind
    func perform() async throws -> some IntentResult { .result() }
}

struct ProbeShortcuts: AppShortcutsProvider {
    static var appShortcuts: [AppShortcut] {
        AppShortcut(intent: AddIntent(), phrases: ["Add \(\.$note) to \(.applicationName)", "Add a \(\.$kind) note to \(.applicationName)", "Add something to \(.applicationName)"], shortTitle: "Add", systemImageName: "plus")
    }
}
