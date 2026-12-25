import AppIntents

// INIX-340: IntentValueQuery (iOS 26 SDK), run on Xcode 27.
@available(iOS 26.0, *)
public struct NameQuery: IntentValueQuery {
    public init() {}
    public func values(for input: String) async throws -> [String] { [] }
}

@available(iOS 26.0, *)
public struct NameIntent: AppIntent {
    public static let title: LocalizedStringResource = "Name"
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}
