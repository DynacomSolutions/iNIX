import AppIntents

// INIX-251: numericFormat in TypeDisplayRepresentation, alone and with synonyms, on entities and enums.
public enum Size: String, AppEnum {
    case small, large
    public static let typeDisplayRepresentation = TypeDisplayRepresentation(name: "Size", numericFormat: "\(placeholder: .int) sizes")
    public static let caseDisplayRepresentations: [Size: DisplayRepresentation] = [.small: "Small", .large: "Large"]
}

public struct CountedEntity: AppEntity {
    public static let typeDisplayRepresentation = TypeDisplayRepresentation(name: "Counted", numericFormat: "\(placeholder: .int) counted things")
    public static let defaultQuery = CountedQuery()
    public var id: String
    public var displayRepresentation: DisplayRepresentation { DisplayRepresentation(title: "\(id)") }
}

public struct CountedQuery: EntityQuery {
    public init() {}
    public func entities(for identifiers: [String]) async throws -> [CountedEntity] { [] }
}

public struct WeightedEntity: AppEntity {
    public static let typeDisplayRepresentation = TypeDisplayRepresentation(name: "Weighted", numericFormat: "\(placeholder: .double) kilos", synonyms: ["heavy", "load"])
    public static let defaultQuery = WeightedQuery()
    public var id: String
    public var displayRepresentation: DisplayRepresentation { DisplayRepresentation(title: "\(id)") }
}

public struct WeightedQuery: EntityQuery {
    public init() {}
    public func entities(for identifiers: [String]) async throws -> [WeightedEntity] { [] }
}

public struct NumericIntent: AppIntent {
    public static let title: LocalizedStringResource = "Numeric"
    @Parameter(title: "Size") public var size: Size
    @Parameter(title: "Counted") public var counted: CountedEntity
    @Parameter(title: "Weighted") public var weighted: WeightedEntity
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}
