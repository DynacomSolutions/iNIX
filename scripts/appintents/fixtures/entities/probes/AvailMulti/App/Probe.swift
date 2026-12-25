import AppIntents

// INIX-457: availability on macOS, watchOS, tvOS and visionOS, alone and with iOS; on an intent, an entity and an enum.

@available(macOS 14.0, *)
public struct MacOnly14Intent: AppIntent {
    public static let title: LocalizedStringResource = "MacOnly14"
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}

@available(macOS 15.0, *)
public struct MacOnly15Intent: AppIntent {
    public static let title: LocalizedStringResource = "MacOnly15"
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}

@available(macOS 26.0, *)
public struct MacOnly26Intent: AppIntent {
    public static let title: LocalizedStringResource = "MacOnly26"
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}

@available(macOS 14.1, *)
public struct Mac141Intent: AppIntent {
    public static let title: LocalizedStringResource = "Mac141"
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}

@available(macOS 14.2, *)
public struct Mac142Intent: AppIntent {
    public static let title: LocalizedStringResource = "Mac142"
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}

@available(macOS 13.0, *)
public struct Mac13Intent: AppIntent {
    public static let title: LocalizedStringResource = "Mac13"
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}

@available(watchOS 10.0, *)
public struct Watch10Intent: AppIntent {
    public static let title: LocalizedStringResource = "Watch10"
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}

@available(watchOS 11.0, *)
public struct Watch11Intent: AppIntent {
    public static let title: LocalizedStringResource = "Watch11"
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}

@available(watchOS 26.0, *)
public struct Watch26Intent: AppIntent {
    public static let title: LocalizedStringResource = "Watch26"
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}

@available(watchOS 10.1, *)
public struct Watch101Intent: AppIntent {
    public static let title: LocalizedStringResource = "Watch101"
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}

@available(watchOS 10.2, *)
public struct Watch102Intent: AppIntent {
    public static let title: LocalizedStringResource = "Watch102"
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}

@available(watchOS 9.0, *)
public struct Watch9Intent: AppIntent {
    public static let title: LocalizedStringResource = "Watch9"
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}

@available(tvOS 17.0, *)
public struct Tv17Intent: AppIntent {
    public static let title: LocalizedStringResource = "Tv17"
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}

@available(tvOS 18.0, *)
public struct Tv18Intent: AppIntent {
    public static let title: LocalizedStringResource = "Tv18"
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}

@available(visionOS 1.0, *)
public struct Vis1Intent: AppIntent {
    public static let title: LocalizedStringResource = "Vis1"
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}

@available(visionOS 2.0, *)
public struct Vis2Intent: AppIntent {
    public static let title: LocalizedStringResource = "Vis2"
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}

@available(iOS 17.0, macOS 14.0, *)
public struct IosMacIntent: AppIntent {
    public static let title: LocalizedStringResource = "IosMac"
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}

@available(iOS 17.0, macOS 14.0, watchOS 10.0, *)
public struct IosMacWatchIntent: AppIntent {
    public static let title: LocalizedStringResource = "IosMacWatch"
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}

@available(iOS 18.0, macOS 15.0, watchOS 11.0, *)
public struct IosMacWatch18Intent: AppIntent {
    public static let title: LocalizedStringResource = "IosMacWatch18"
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}

@available(iOS 17.2, macOS 14.2, watchOS 10.2, tvOS 17.2, visionOS 1.1, *)
public struct IosAllIntent: AppIntent {
    public static let title: LocalizedStringResource = "IosAll"
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}

@available(iOS 26.0, macOS 26.0, watchOS 26.0, tvOS 26.0, visionOS 26.0, *)
public struct IosAll26Intent: AppIntent {
    public static let title: LocalizedStringResource = "IosAll26"
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}

@available(iOS 16.0, macOS 13.0, watchOS 9.0, *)
public struct Ios16Mac13Intent: AppIntent {
    public static let title: LocalizedStringResource = "Ios16Mac13"
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}

@available(iOS 17.0, macOS 14.0, watchOS 10.0, *)
public struct MultiEntity: AppEntity {
    public static let typeDisplayRepresentation: TypeDisplayRepresentation = "Multi"
    public static let defaultQuery = MultiQuery()
    public var id: String
    public var displayRepresentation: DisplayRepresentation { DisplayRepresentation(title: "\(id)") }
}

@available(iOS 17.0, macOS 14.0, watchOS 10.0, *)
public struct MultiQuery: EntityQuery {
    public init() {}
    public func entities(for identifiers: [String]) async throws -> [MultiEntity] { [] }
}

@available(iOS 17.0, macOS 14.0, watchOS 10.0, *)
public enum MultiKind: String, AppEnum {
    case one, two
    public static let typeDisplayRepresentation: TypeDisplayRepresentation = "Multi kind"
    public static let caseDisplayRepresentations: [MultiKind: DisplayRepresentation] = [.one: "One", .two: "Two"]
}

@available(iOS 17.0, macOS 14.0, watchOS 10.0, *)
public struct MultiUseIntent: AppIntent {
    public static let title: LocalizedStringResource = "Multi use"
    @Parameter(title: "Entity") public var entity: MultiEntity
    @Parameter(title: "Kind") public var kind: MultiKind
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}
