import AppIntents

// INIX-499: options on a @UnionValue parameter: optionsProvider, description, an array, an optional.
@available(iOS 27.0, *)
public struct NoteEntity: AppEntity {
    public static let typeDisplayRepresentation: TypeDisplayRepresentation = "Note"
    public static let defaultQuery = NoteQuery()
    public var id: String
    public var displayRepresentation: DisplayRepresentation { DisplayRepresentation(title: "\(id)") }
}

@available(iOS 27.0, *)
public struct NoteQuery: EntityQuery {
    public init() {}
    public func entities(for identifiers: [String]) async throws -> [NoteEntity] { [] }
}

@available(iOS 27.0, *)
@UnionValue
public enum Pick: Sendable {
    case note(NoteEntity)
    case text(String)
}

@available(iOS 27.0, *)
public struct PickOptions: DynamicOptionsProvider {
    public init() {}
    public func results() async throws -> [Pick] { [] }
}

@available(iOS 27.0, *)
public struct OptionsIntent: AppIntent {
    public static let title: LocalizedStringResource = "Options"
    @Parameter(title: "Provided", optionsProvider: PickOptions()) public var provided: Pick
    @Parameter(title: "Described", description: "The pick") public var described: Pick
    @Parameter(title: "Many") public var many: [Pick]
    @Parameter(title: "Maybe") public var maybe: Pick?
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}
