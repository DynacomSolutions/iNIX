import AppIntents

// INIX-491: @UnionValue case names that differ from the payload type names, a camel-case name, Int and Bool payloads, an optional parameter and a second union.
@available(iOS 27.0, *)
public struct NoteEntity: AppEntity {
    public static let typeDisplayRepresentation: TypeDisplayRepresentation = "Memo"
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
public enum Choice: Sendable {
    case first(NoteEntity)
    case secondItem(Int)
    case isOn(Bool)
}

@available(iOS 27.0, *)
@UnionValue
public enum Other: Sendable {
    case label(String)
    case amount(Double)
}

@available(iOS 27.0, *)
public struct ChoiceIntent: AppIntent {
    public static let title: LocalizedStringResource = "Choice"
    @Parameter(title: "Choice") public var choice: Choice
    @Parameter(title: "Other") public var other: Other?
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}
