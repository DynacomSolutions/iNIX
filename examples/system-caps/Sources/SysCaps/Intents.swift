import AppIntents

public struct OpenNoteIntent: AppIntent {
    public static let title: LocalizedStringResource = "Open note"
    @Parameter(title: "Note") public var name: String
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}

public struct SysCapsShortcuts: AppShortcutsProvider {
    public static var appShortcuts: [AppShortcut] {
        AppShortcut(intent: OpenNoteIntent(), phrases: ["Open a note in \(.applicationName)"], shortTitle: "Open note", systemImageName: "note.text")
    }
}
