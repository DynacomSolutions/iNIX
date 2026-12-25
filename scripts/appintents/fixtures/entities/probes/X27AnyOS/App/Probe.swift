import AppIntents

// INIX-340: @available(anyAppleOS ...) on an intent, an entity, a query and an enum.
@available(anyAppleOS 27.0, *)
public struct AnyOSIntent: AppIntent {
    public static let title: LocalizedStringResource = "Any OS"
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}

@available(anyAppleOS 26.0, *)
public struct AnyOS26Intent: AppIntent {
    public static let title: LocalizedStringResource = "Any OS 26"
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}

@available(anyAppleOS 26.0, *)
public enum Mode: String, AppEnum {
    case fast, slow
    public static let typeDisplayRepresentation: TypeDisplayRepresentation = "Mode"
    public static let caseDisplayRepresentations: [Mode: DisplayRepresentation] = [.fast: "Fast", .slow: "Slow"]
}

@available(anyAppleOS 26.0, *)
public struct ModeIntent: AppIntent {
    public static let title: LocalizedStringResource = "Mode"
    @Parameter(title: "Mode") public var mode: Mode
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}

@available(iOS 27.0, macOS 27.0, *)
public struct MixedIntent: AppIntent {
    public static let title: LocalizedStringResource = "Mixed"
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}
