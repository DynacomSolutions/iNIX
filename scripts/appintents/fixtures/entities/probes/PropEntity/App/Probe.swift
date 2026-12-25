import AppIntents

// INIX-251: @Property whose type is another entity (plain, optional, array).
public struct OwnerEntity: AppEntity {
    public static let typeDisplayRepresentation: TypeDisplayRepresentation = "Owner"
    public static let defaultQuery = OwnerQuery()
    public var id: String
    @Property(title: "Name") public var name: String
    public var displayRepresentation: DisplayRepresentation { DisplayRepresentation(title: "\(name)") }
}

public struct OwnerQuery: EntityQuery {
    public init() {}
    public func entities(for identifiers: [String]) async throws -> [OwnerEntity] { [] }
}

public struct ThingEntity: AppEntity {
    public static let typeDisplayRepresentation: TypeDisplayRepresentation = "Thing"
    public static let defaultQuery = ThingQuery()
    public var id: String
    @Property(title: "Owner") public var owner: OwnerEntity
    @Property(title: "Reviewer") public var reviewer: OwnerEntity?
    @Property(title: "Helpers") public var helpers: [OwnerEntity]
    public var displayRepresentation: DisplayRepresentation { DisplayRepresentation(title: "\(id)") }
}

public struct ThingQuery: EntityQuery {
    public init() {}
    public func entities(for identifiers: [String]) async throws -> [ThingEntity] { [] }
}

public struct ThingIntent: AppIntent {
    public static let title: LocalizedStringResource = "Thing"
    @Parameter(title: "Thing") public var thing: ThingEntity
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}
