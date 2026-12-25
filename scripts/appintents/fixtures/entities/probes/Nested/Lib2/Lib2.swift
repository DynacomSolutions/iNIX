import AppIntents

public enum OtherKind: String, AppEnum {
    case red, blue = "raw-blue"
    public static let typeDisplayRepresentation: TypeDisplayRepresentation = "Other Kind"
    public static let caseDisplayRepresentations: [OtherKind: DisplayRepresentation] = [.red: "Red", .blue: "Blue"]
}
public struct OtherEntity: AppEntity {
    public static let typeDisplayRepresentation: TypeDisplayRepresentation = "Other Entity"
    public static let defaultQuery = OtherQuery()
    public var id: String
    public var displayRepresentation: DisplayRepresentation { DisplayRepresentation(title: "\(id)") }
}
public struct OtherQuery: EntityQuery {
    public init() {}
    public func entities(for identifiers: [String]) async throws -> [OtherEntity] { [] }
}
public struct OtherIntent: AppIntent {
    public static let title: LocalizedStringResource = "Other intent"
    @Parameter(title: "Entity") public var entity: OtherEntity
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}
public struct OtherPackage: AppIntentsPackage {}
