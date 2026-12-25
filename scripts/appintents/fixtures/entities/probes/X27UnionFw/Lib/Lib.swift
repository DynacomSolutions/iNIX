import AppIntents

// INIX-499: a @UnionValue in a framework, used by the app's intent.
public struct LibPackage: AppIntentsPackage {}

@available(iOS 27.0, *)
public struct LibNote: AppEntity {
    public static let typeDisplayRepresentation: TypeDisplayRepresentation = "Lib note"
    public static let defaultQuery = LibNoteQuery()
    public var id: String
    public var displayRepresentation: DisplayRepresentation { DisplayRepresentation(title: "\(id)") }
}

@available(iOS 27.0, *)
public struct LibNoteQuery: EntityQuery {
    public init() {}
    public func entities(for identifiers: [String]) async throws -> [LibNote] { [] }
}

@available(iOS 27.0, *)
@UnionValue
public enum LibPick: Sendable {
    case note(LibNote)
    case text(String)
}

@available(iOS 27.0, *)
public struct LibIntent: AppIntent {
    public static let title: LocalizedStringResource = "Lib intent"
    @Parameter(title: "Pick") public var pick: LibPick
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}
