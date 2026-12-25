import AppIntents
import CoreSpotlight

// INIX-423: IndexedEntity (iOS 18). IndexedEntityQuery needs iOS 27 and stays with 5.INIX-340.
@available(iOS 18.0, *)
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

@available(iOS 18.0, *)
public struct NoteQuery: EntityQuery {
    public init() {}
    public func entities(for identifiers: [String]) async throws -> [NoteEntity] { [] }
}

@available(iOS 18.0, *)
public struct NoteIntent: AppIntent {
    public static let title: LocalizedStringResource = "Note"
    @Parameter(title: "Note") public var note: NoteEntity
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}
