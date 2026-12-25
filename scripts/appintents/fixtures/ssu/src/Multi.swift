import AppIntents
import SwiftUI

// INIX-342 oracle probe: several parameters in one phrase (entity and entity, enum and entity, enum and enum).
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

struct FolderEntity: AppEntity {
    static let typeDisplayRepresentation: TypeDisplayRepresentation = "Folder"
    static let defaultQuery = FolderQuery()
    var id: String
    var displayRepresentation: DisplayRepresentation { DisplayRepresentation(title: "\(id)") }
}

struct FolderQuery: EntityQuery {
    func entities(for identifiers: [String]) async throws -> [FolderEntity] { identifiers.map { FolderEntity(id: $0) } }
    func suggestedEntities() async throws -> [FolderEntity] { [] }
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

struct FileNoteIntent: AppIntent {
    static let title: LocalizedStringResource = "File note"
    @Parameter(title: "Note") var note: NoteEntity
    @Parameter(title: "Folder") var folder: FolderEntity
    func perform() async throws -> some IntentResult { .result() }
}

struct AddNoteIntent: AppIntent {
    static let title: LocalizedStringResource = "Add note"
    @Parameter(title: "Kind") var kind: NoteKind
    @Parameter(title: "Note") var note: NoteEntity
    func perform() async throws -> some IntentResult { .result() }
}

struct RankNoteIntent: AppIntent {
    static let title: LocalizedStringResource = "Rank note"
    @Parameter(title: "Priority") var priority: Priority
    @Parameter(title: "Kind") var kind: NoteKind
    func perform() async throws -> some IntentResult { .result() }
}

struct ProbeShortcuts: AppShortcutsProvider {
    static var appShortcuts: [AppShortcut] {
        AppShortcut(intent: FileNoteIntent(), phrases: ["File \(\.$note) in \(\.$folder) with \(.applicationName)"], shortTitle: "File note", systemImageName: "folder")
        AppShortcut(intent: AddNoteIntent(), phrases: ["Add \(\.$kind) \(\.$note) to \(.applicationName)"], shortTitle: "Add note", systemImageName: "plus")
        AppShortcut(intent: RankNoteIntent(), phrases: ["Set \(\.$priority) \(\.$kind) in \(.applicationName)"], shortTitle: "Rank note", systemImageName: "flag")
    }
}
