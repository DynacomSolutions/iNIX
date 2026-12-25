import AppIntents
import EntLib2

// INIX-423: EntLib's package includes EntLib2's; the app's package includes only EntLib's.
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
    @Parameter(title: "Other") public var other: OtherEntity
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}
public struct LibPackage: AppIntentsPackage {
    public static var includedPackages: [any AppIntentsPackage.Type] { [OtherPackage.self] }
}
