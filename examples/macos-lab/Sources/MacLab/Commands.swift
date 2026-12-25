import SwiftUI

/// SwiftUI menu commands: a custom menu, a replaced standard group and a keyboard shortcut.
struct LabCommands: Commands {
    @Environment(\.openWindow) private var openWindow

    var body: some Commands {
        CommandMenu("Lab") {
            Button("Open Inspector") { openWindow(id: SceneID.inspector, value: "general") }
                .keyboardShortcut("i", modifiers: [.command, .option])
            Button("Open Utilities") { openWindow(id: SceneID.utilities) }
                .keyboardShortcut("u", modifiers: [.command, .shift])
            Divider()
            Button("Open Table Document\u{2026}") { NotificationCenter.default.post(name: LabNotification.openTable, object: nil) }
        }
        CommandGroup(after: .help) {
            Link("Lab documentation", destination: URL(string: "https://example.invalid/inix-macos-lab")!)
        }
    }
}
