import AppIntents

// INIX-491: allowedExecutionTargets set on an entity, with several members in non-bit order, and against its default query's.
@available(iOS 27.0, *)
public struct OwnEntity: AppEntity {
    public static let typeDisplayRepresentation: TypeDisplayRepresentation = "Own"
    public static let defaultQuery = OwnQuery()
    public static let allowedExecutionTargets: IntentExecutionTargets = [.widgetKitExtension, .main, .appIntentsExtension]
    public var id: String
    public var displayRepresentation: DisplayRepresentation { DisplayRepresentation(title: "\(id)") }
}

@available(iOS 27.0, *)
public struct OwnQuery: EntityQuery {
    public init() {}
    public func entities(for identifiers: [String]) async throws -> [OwnEntity] { [] }
}

@available(iOS 27.0, *)
public struct BothEntity: AppEntity {
    public static let typeDisplayRepresentation: TypeDisplayRepresentation = "Both"
    public static let defaultQuery = BothQuery()
    public static let allowedExecutionTargets: IntentExecutionTargets = [.main]
    public var id: String
    public var displayRepresentation: DisplayRepresentation { DisplayRepresentation(title: "\(id)") }
}

@available(iOS 27.0, *)
public struct BothQuery: EntityQuery {
    public static let allowedExecutionTargets: IntentExecutionTargets = [.appIntentsExtension, .main]
    public init() {}
    public func entities(for identifiers: [String]) async throws -> [BothEntity] { [] }
}

@available(iOS 27.0, *)
public struct OrderIntent: AppIntent {
    public static let title: LocalizedStringResource = "Order"
    public static let allowedExecutionTargets: IntentExecutionTargets = [.widgetKitExtension, .appIntentsExtension, .main, .default]
    @Parameter(title: "Own") public var own: OwnEntity
    @Parameter(title: "Both") public var both: BothEntity
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}
