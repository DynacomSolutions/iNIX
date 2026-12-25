import AppIntents

// INIX-204 probe: an AppEnum, an AppEntity with its EntityQuery and an intent that uses both, so Metadata.appintents gets enums, entities and queries.
public enum NoteKind: String, AppEnum {
    case text, checklist
    public static let typeDisplayRepresentation: TypeDisplayRepresentation = "Note Kind"
    public static let caseDisplayRepresentations: [NoteKind: DisplayRepresentation] = [.text: "Text", .checklist: "Checklist"]
}

public struct NoteEntity: AppEntity {
    public static let typeDisplayRepresentation: TypeDisplayRepresentation = "Note"
    public static let defaultQuery = NoteQuery()
    public var id: String
    @Property(title: "Title") public var title: String
    public var displayRepresentation: DisplayRepresentation { DisplayRepresentation(title: "\(title)") }
    public init(id: String, title: String) { self.id = id; self.title = title }
}

public struct NoteQuery: EntityQuery {
    public init() {}
    public func entities(for identifiers: [String]) async throws -> [NoteEntity] { identifiers.map { NoteEntity(id: $0, title: $0) } }
    public func suggestedEntities() async throws -> [NoteEntity] { [] }
}

public struct ShowNoteIntent: AppIntent {
    public static let title: LocalizedStringResource = "Show note"
    @Parameter(title: "Note") public var note: NoteEntity
    @Parameter(title: "Kind", default: .text) public var kind: NoteKind
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}
