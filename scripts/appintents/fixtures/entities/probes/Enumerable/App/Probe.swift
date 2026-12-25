import AppIntents

// INIX-423: EnumerableEntityQuery (capability bit 1), alone and together with EntityStringQuery.
public struct ColourEntity: AppEntity {
    public static let typeDisplayRepresentation: TypeDisplayRepresentation = "Colour"
    public static let defaultQuery = ColourQuery()
    public var id: String
    public var displayRepresentation: DisplayRepresentation { DisplayRepresentation(title: "\(id)") }
}
public struct ColourQuery: EnumerableEntityQuery {
    public init() {}
    public func entities(for identifiers: [String]) async throws -> [ColourEntity] { [] }
    public func allEntities() async throws -> [ColourEntity] { [] }
}

public struct ShadeEntity: AppEntity {
    public static let typeDisplayRepresentation: TypeDisplayRepresentation = "Shade"
    public static let defaultQuery = ShadeQuery()
    public var id: String
    public var displayRepresentation: DisplayRepresentation { DisplayRepresentation(title: "\(id)") }
}
public struct ShadeQuery: EnumerableEntityQuery, EntityStringQuery {
    public init() {}
    public func entities(for identifiers: [String]) async throws -> [ShadeEntity] { [] }
    public func allEntities() async throws -> [ShadeEntity] { [] }
    public func entities(matching string: String) async throws -> [ShadeEntity] { [] }
}

public struct ColourIntent: AppIntent {
    public static let title: LocalizedStringResource = "Colour"
    @Parameter(title: "Colour") public var colour: ColourEntity
    @Parameter(title: "Shade") public var shade: ShadeEntity
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}
