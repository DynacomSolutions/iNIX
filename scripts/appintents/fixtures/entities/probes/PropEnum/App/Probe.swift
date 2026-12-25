import AppIntents

// INIX-251: @Property of enum type (plain, optional, array) and of arrays of scalars.
public enum Level: String, AppEnum {
    case low, high
    public static let typeDisplayRepresentation: TypeDisplayRepresentation = "Level"
    public static let caseDisplayRepresentations: [Level: DisplayRepresentation] = [.low: "Low", .high: "High"]
}

public struct EnumPropEntity: AppEntity {
    public static let typeDisplayRepresentation: TypeDisplayRepresentation = "Enum Prop"
    public static let defaultQuery = EnumPropQuery()
    public var id: String
    @Property(title: "Level") public var level: Level
    @Property(title: "Backup level") public var backup: Level?
    @Property(title: "Levels") public var levels: [Level]
    @Property(title: "Tags") public var tags: [String]
    @Property(title: "Counts") public var counts: [Int]
    public var displayRepresentation: DisplayRepresentation { DisplayRepresentation(title: "\(id)") }
}

public struct EnumPropQuery: EntityQuery {
    public init() {}
    public func entities(for identifiers: [String]) async throws -> [EnumPropEntity] { [] }
}

public struct EnumPropIntent: AppIntent {
    public static let title: LocalizedStringResource = "Enum prop"
    @Parameter(title: "Entity") public var entity: EnumPropEntity
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}
