import AppIntents

// INIX-463: @available with unavailable and deprecated on an intent, an entity (and its query) and an enum.
@available(iOS, unavailable)
public struct IosUnavailableIntent: AppIntent {
    public static let title: LocalizedStringResource = "IosUnavailable"
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}

@available(macOS, unavailable)
public struct MacUnavailableIntent: AppIntent {
    public static let title: LocalizedStringResource = "MacUnavailable"
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}

@available(iOS, introduced: 17.0, deprecated: 18.0)
public struct DeprecatedIntent: AppIntent {
    public static let title: LocalizedStringResource = "Deprecated"
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}

@available(iOS, introduced: 17.0, deprecated: 18.0, message: "use another")
public struct DeprecatedMessageIntent: AppIntent {
    public static let title: LocalizedStringResource = "DeprecatedMessage"
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}

@available(iOS, deprecated: 18.0)
public struct DeprecatedOnlyIntent: AppIntent {
    public static let title: LocalizedStringResource = "DeprecatedOnly"
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}

@available(*, deprecated)
public struct StarDeprecatedIntent: AppIntent {
    public static let title: LocalizedStringResource = "StarDeprecated"
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}

@available(watchOS, unavailable)
@available(iOS 17.0, *)
public struct WatchUnavailableIntent: AppIntent {
    public static let title: LocalizedStringResource = "WatchUnavailable"
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}

@available(iOS, introduced: 17.0, obsoleted: 19.0)
public struct ObsoletedIntent: AppIntent {
    public static let title: LocalizedStringResource = "Obsoleted"
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}

@available(iOS, deprecated: 18.0)
public struct DepEntity: AppEntity {
    public static let typeDisplayRepresentation: TypeDisplayRepresentation = "DepEntity"
    public static let defaultQuery = DepQuery()
    public var id: String
    public var displayRepresentation: DisplayRepresentation { DisplayRepresentation(title: "\(id)") }
}

@available(iOS, deprecated: 18.0)
public struct DepQuery: EntityQuery {
    public init() {}
    public func entities(for identifiers: [String]) async throws -> [DepEntity] { [] }
}

@available(iOS, deprecated: 18.0)
public enum DepEnum: String, AppEnum {
    case a, b
    public static let typeDisplayRepresentation: TypeDisplayRepresentation = "DepEnum"
    public static let caseDisplayRepresentations: [DepEnum: DisplayRepresentation] = [.a: "A", .b: "B"]
}
