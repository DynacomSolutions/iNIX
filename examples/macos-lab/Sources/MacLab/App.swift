import SwiftUI
import ShareCore

@main
struct MacLabApp: App {
    @NSApplicationDelegateAdaptor(LabAppDelegate.self) private var delegate
    @State private var model = LabModel()

    var body: some Scene {
        // Document windows: one per NoteDocument (UTI declared in Info.plist).
        DocumentGroup(newDocument: NoteDocument()) { file in
            NoteEditor(document: file.$document)
        }
        .commands { LabCommands() }

        // Secondary windows: a repeatable group and a single-instance window.
        WindowGroup("Inspector", id: SceneID.inspector, for: String.self) { $topic in
            InspectorView(topic: topic ?? "general").environment(model)
        }
        .defaultSize(width: 420, height: 320)
        .defaultPosition(.topTrailing)

        Window("Utilities", id: SceneID.utilities) {
            UtilitiesView().environment(model)
        }
        .windowResizability(.contentSize)

        Settings { SettingsView().environment(model) }

        MenuBarExtra("Lab", systemImage: "hammer") {
            Button("Reveal lab folder") { model.revealLabFolder() }
            Divider()
            Button("Quit") { NSApplication.shared.terminate(nil) }
        }
    }
}
