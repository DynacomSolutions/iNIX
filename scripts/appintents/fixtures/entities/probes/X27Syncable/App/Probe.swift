import AppIntents

// INIX-340: SyncableEntity and SyncableEntityIdentifier (iOS 27 SDK).
@available(iOS 27.0, *)
public struct DocEntity: SyncableEntity {
    public static let typeDisplayRepresentation: TypeDisplayRepresentation = "Doc"
    public static let defaultQuery = DocQuery()
    public var id: SyncableEntityIdentifier<String, String>
    public var displayRepresentation: DisplayRepresentation { DisplayRepresentation(title: "doc") }
}

@available(iOS 27.0, *)
public struct DocQuery: EntityQuery {
    public init() {}
    public func entities(for identifiers: [SyncableEntityIdentifier<String, String>]) async throws -> [DocEntity] { [] }
}

@available(iOS 27.0, *)
public struct DocIntent: AppIntent {
    public static let title: LocalizedStringResource = "Doc"
    @Parameter(title: "Doc") public var doc: DocEntity
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}
