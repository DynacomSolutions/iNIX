import AppIntents

// INIX-251: entities, queries and enums in a module other than the app. The app uses them as parameters, with and without defaults.
public enum LibKind: String, AppEnum {
    case one, two
    case three = "raw-three"
    public static let typeDisplayRepresentation: TypeDisplayRepresentation = "Lib Kind"
    public static let caseDisplayRepresentations: [LibKind: DisplayRepresentation] = [.one: "One", .two: "Second", .three: "Third"]
}

public struct LibEntity: AppEntity {
    public static let typeDisplayRepresentation: TypeDisplayRepresentation = "Lib Entity"
    public static let defaultQuery = LibQuery()
    public var id: String
    @Property(title: "Title") public var title: String
    public var displayRepresentation: DisplayRepresentation { DisplayRepresentation(title: "\(title)") }
}

public struct LibQuery: EntityQuery {
    public init() {}
    public func entities(for identifiers: [String]) async throws -> [LibEntity] { [] }
}

public struct SearchEntity: AppEntity {
    public static let typeDisplayRepresentation: TypeDisplayRepresentation = "Search Entity"
    public static let defaultQuery = SearchQuery()
    public var id: String
    public var displayRepresentation: DisplayRepresentation { DisplayRepresentation(title: "\(id)") }
}

public struct SearchQuery: EntityStringQuery {
    public init() {}
    public func entities(for identifiers: [String]) async throws -> [SearchEntity] { [] }
    public func entities(matching string: String) async throws -> [SearchEntity] { [] }
}

public struct LibIntent: AppIntent {
    public static let title: LocalizedStringResource = "Lib intent"
    @Parameter(title: "Entity") public var entity: LibEntity
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}

public struct LibPackage: AppIntentsPackage {}
