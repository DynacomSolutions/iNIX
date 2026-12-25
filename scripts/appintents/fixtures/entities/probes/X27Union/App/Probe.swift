import AppIntents

// INIX-491: @UnionValue (AppUnionValue, iOS 27 SDK) over entities and a primitive, as a parameter and as an intent result.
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
public struct TaskEntity: AppEntity {
    public static let typeDisplayRepresentation: TypeDisplayRepresentation = "Task"
    public static let defaultQuery = TaskQuery()
    public var id: String
    public var displayRepresentation: DisplayRepresentation { DisplayRepresentation(title: "\(id)") }
}

@available(iOS 27.0, *)
public struct TaskQuery: EntityQuery {
    public init() {}
    public func entities(for identifiers: [String]) async throws -> [TaskEntity] { [] }
}

@available(iOS 27.0, *)
@UnionValue
public enum Pick: Sendable {
    case note(NoteEntity)
    case task(TaskEntity)
    case text(String)
}

@available(iOS 27.0, *)
public struct PickIntent: AppIntent {
    public static let title: LocalizedStringResource = "Pick"
    @Parameter(title: "Pick") public var pick: Pick
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}
