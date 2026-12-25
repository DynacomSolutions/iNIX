import AppIntents

// INIX-204: our own source with generic names. Its structure (AppEnum with four cases, two AppEntity with an EntityStringQuery each, one intent using
// them) is what a public Xcode 27.0 beta app's metadata shows; names and strings are replaced so no third-party content is committed.
public enum ModeAppEnum: String, AppEnum {
    case one, two, three, four
    public static let typeDisplayRepresentation: TypeDisplayRepresentation = "Mode"
    public static let caseDisplayRepresentations: [ModeAppEnum: DisplayRepresentation] = [
        .one: "One", .two: "Two", .three: "Three", .four: "Four"]
}

public struct AlphaEntity: AppEntity {
    public static let typeDisplayRepresentation: TypeDisplayRepresentation = "Alpha"
    public static let defaultQuery = AlphaEntityQuery()
    public var id: String
    public var displayRepresentation: DisplayRepresentation { DisplayRepresentation(title: "\(id)") }
}

public struct AlphaEntityQuery: EntityStringQuery {
    public init() {}
    public func entities(for identifiers: [String]) async throws -> [AlphaEntity] { [] }
    public func entities(matching string: String) async throws -> [AlphaEntity] { [] }
}

public struct BetaEntity: AppEntity {
    public static let typeDisplayRepresentation: TypeDisplayRepresentation = "Beta"
    public static let defaultQuery = BetaEntityQuery()
    public var id: String
    public var displayRepresentation: DisplayRepresentation { DisplayRepresentation(title: "\(id)") }
}

public struct BetaEntityQuery: EntityStringQuery {
    public init() {}
    public func entities(for identifiers: [String]) async throws -> [BetaEntity] { [] }
    public func entities(matching string: String) async throws -> [BetaEntity] { [] }
}

// Intent so that actions is not empty (Xcode writes no folder without one); not compared.
public struct PingIntent: AppIntent {
    public static let title: LocalizedStringResource = "Ping"
    @Parameter(title: "Mode") public var mode: ModeAppEnum
    @Parameter(title: "Alpha") public var alpha: AlphaEntity
    @Parameter(title: "Beta") public var beta: BetaEntity
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}
