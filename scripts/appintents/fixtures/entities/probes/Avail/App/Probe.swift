import AppIntents

// INIX-423: availability of intents (Xcode 26.0 writes an empty mangledTypeName for an intent introduced in iOS 18.0 or later; where the limit lies).

public struct PlainIntent: AppIntent {
    public static let title: LocalizedStringResource = "Plain"
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}

@available(iOS 16.0, *)
public struct Ios16Intent: AppIntent {
    public static let title: LocalizedStringResource = "Ios16"
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}

@available(iOS 17.0, *)
public struct Ios17Intent: AppIntent {
    public static let title: LocalizedStringResource = "Ios17"
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}

@available(iOS 17.4, *)
public struct Ios174Intent: AppIntent {
    public static let title: LocalizedStringResource = "Ios174"
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}

@available(iOS 18.0, *)
public struct Ios18Intent: AppIntent {
    public static let title: LocalizedStringResource = "Ios18"
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}

@available(iOS 18.4, *)
public struct Ios184Intent: AppIntent {
    public static let title: LocalizedStringResource = "Ios184"
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}

@available(iOS 26.0, *)
public struct Ios26Intent: AppIntent {
    public static let title: LocalizedStringResource = "Ios26"
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}


@available(iOS 17.1, *)
public struct Ios171Intent: AppIntent {
    public static let title: LocalizedStringResource = "Ios171"
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}

@available(iOS 17.2, *)
public struct Ios172Intent: AppIntent {
    public static let title: LocalizedStringResource = "Ios172"
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}

@available(iOS 17.3, *)
public struct Ios173Intent: AppIntent {
    public static let title: LocalizedStringResource = "Ios173"
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}
