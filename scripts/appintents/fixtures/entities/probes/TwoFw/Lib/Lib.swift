import AppIntents

public enum LibKind: String, AppEnum {
    case one, two = "raw-two"
    public static let typeDisplayRepresentation: TypeDisplayRepresentation = "Lib Kind"
    public static let caseDisplayRepresentations: [LibKind: DisplayRepresentation] = [.one: "One", .two: "Two"]
}
public struct LibEntity: AppEntity {
    public static let typeDisplayRepresentation: TypeDisplayRepresentation = "Lib Entity"
    public static let defaultQuery = LibQuery()
    public var id: String
    public var displayRepresentation: DisplayRepresentation { DisplayRepresentation(title: "\(id)") }
}
public struct LibQuery: EntityQuery {
    public init() {}
    public func entities(for identifiers: [String]) async throws -> [LibEntity] { [] }
}
public struct LibIntent: AppIntent {
    public static let title: LocalizedStringResource = "Lib intent"
    @Parameter(title: "Entity") public var entity: LibEntity
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}
public struct LibPackage: AppIntentsPackage {}
