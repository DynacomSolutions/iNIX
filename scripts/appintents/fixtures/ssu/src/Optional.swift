import AppIntents
import SwiftUI

// INIX-342 oracle probe: optional parameters and parameters with a default that are not in the phrase.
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

enum Priority: String, AppEnum {
    case low, high
    static let typeDisplayRepresentation: TypeDisplayRepresentation = "Priority"
    static let caseDisplayRepresentations: [Priority: DisplayRepresentation] = [.low: "Low", .high: "High"]
}

struct ShowNoteIntent: AppIntent {
    static let title: LocalizedStringResource = "Show note"
    @Parameter(title: "Kind") var kind: NoteKind
    @Parameter(title: "Note") var note: NoteEntity?
    @Parameter(title: "Priority") var priority: Priority?
    @Parameter(title: "Other priority", default: .low) var other: Priority
    func perform() async throws -> some IntentResult { .result() }
}

struct ProbeShortcuts: AppShortcutsProvider {
    static var appShortcuts: [AppShortcut] {
        AppShortcut(intent: ShowNoteIntent(), phrases: ["Show \(\.$kind) notes in \(.applicationName)"], shortTitle: "Show note", systemImageName: "doc")
    }
}
