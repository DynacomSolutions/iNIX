import AppIntents
import CoreSpotlight

// INIX-340: IndexedEntityQuery (iOS 27 SDK) on an IndexedEntity.
@available(iOS 27.0, *)
public struct NoteEntity: IndexedEntity {
    public static let typeDisplayRepresentation: TypeDisplayRepresentation = "Note"
    public static let defaultQuery = NoteQuery()
    public var id: String
    @Property(title: "Title") public var title: String
    public var displayRepresentation: DisplayRepresentation { DisplayRepresentation(title: "\(title)") }
    public var attributeSet: CSSearchableItemAttributeSet {
        let set = CSSearchableItemAttributeSet(contentType: .text); set.title = title; return set
    }
}

@available(iOS 27.0, *)
public struct NoteQuery: IndexedEntityQuery {
    public init() {}
    public func entities(for identifiers: [String]) async throws -> [NoteEntity] { [] }
    public func reindexEntities(for identifiers: [String], indexDescription: CSSearchableIndexDescription) async throws {}
    public func reindexAllEntities(indexDescription: CSSearchableIndexDescription) async throws {}
}

@available(iOS 27.0, *)
public struct NoteIntent: AppIntent {
    public static let title: LocalizedStringResource = "Note"
    @Parameter(title: "Note") public var note: NoteEntity
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}
