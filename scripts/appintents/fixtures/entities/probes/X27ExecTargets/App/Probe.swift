import AppIntents

// INIX-340: allowedExecutionTargets (iOS 27 SDK) on intents and an entity query.
@available(iOS 27.0, *)
public struct MainOnlyIntent: AppIntent {
    public static let title: LocalizedStringResource = "Main only"
    public static let allowedExecutionTargets: IntentExecutionTargets = [.main]
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}

@available(iOS 27.0, *)
public struct ExtensionIntent: AppIntent {
    public static let title: LocalizedStringResource = "Extension"
    public static let allowedExecutionTargets: IntentExecutionTargets = [.appIntentsExtension, .widgetKitExtension]
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}

@available(iOS 27.0, *)
public struct DefaultTargetsIntent: AppIntent {
    public static let title: LocalizedStringResource = "Default targets"
    public static let allowedExecutionTargets: IntentExecutionTargets = .default
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}

@available(iOS 27.0, *)
public struct ItemEntity: AppEntity {
    public static let typeDisplayRepresentation: TypeDisplayRepresentation = "Item"
    public static let defaultQuery = ItemQuery()
    public var id: String
    public var displayRepresentation: DisplayRepresentation { DisplayRepresentation(title: "\(id)") }
}

@available(iOS 27.0, *)
public struct ItemQuery: EntityQuery {
    public static let allowedExecutionTargets: IntentExecutionTargets = [.main, .appIntentsExtension]
    public init() {}
    public func entities(for identifiers: [String]) async throws -> [ItemEntity] { [] }
}

@available(iOS 27.0, *)
public struct ItemIntent: AppIntent {
    public static let title: LocalizedStringResource = "Item"
    @Parameter(title: "Item") public var item: ItemEntity
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}
