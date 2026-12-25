import AppIntents

// INIX-423: an App Shortcuts provider with its intent in a dependency.
public struct LibIntent: AppIntent {
    public static let title: LocalizedStringResource = "Lib intent"
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}
public struct LibShortcuts: AppShortcutsProvider {
    public static var appShortcuts: [AppShortcut] {
        AppShortcut(intent: LibIntent(), phrases: ["Run lib in \(.applicationName)"], shortTitle: "Lib", systemImageName: "star")
    }
}
public struct LibPackage: AppIntentsPackage {}
