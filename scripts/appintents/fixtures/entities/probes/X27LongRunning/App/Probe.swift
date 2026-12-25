import AppIntents

// INIX-340: LongRunningIntent (iOS 27 SDK), beside ProgressReportingIntent (iOS 17).
@available(iOS 27.0, *)
public struct RenderIntent: LongRunningIntent {
    public static let title: LocalizedStringResource = "Render"
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}

@available(iOS 17.0, *)
public struct ProgressIntent: ProgressReportingIntent {
    public static let title: LocalizedStringResource = "Progress"
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}
