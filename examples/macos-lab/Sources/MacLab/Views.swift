import SwiftUI
import UniformTypeIdentifiers
import ShareCore

struct InspectorView: View {
    let topic: String
    @Environment(LabModel.self) private var model

    var body: some View {
        Form {
            LabeledContent("Topic", value: topic)
            LabeledContent("Date", value: model.today)
            LabeledContent("Status", value: model.status)
        }
        .padding()
    }
}

struct UtilitiesView: View {
    @Environment(LabModel.self) private var model
    @State private var text = "hello"

    var body: some View {
        @Bindable var model = model
        VStack(alignment: .leading, spacing: 8) {
            GroupBox("Sandbox bookmark") {
                HStack {
                    Button("Choose folder\u{2026}") { model.chooseFolder() }
                    Button("List folder") { model.revealLabFolder() }
                }
            }
            GroupBox("Keychain") {
                HStack {
                    SecureField("Secret", text: $model.secret)
                    Button("Save") { model.saveSecret() }
                    Button("Read") { model.readSecret() }
                }
            }
            GroupBox("Helpers") {
                HStack {
                    TextField("Text", text: $text)
                    Button("XPC reverse") { Task { await model.callHelper(text) } }
                    Text(model.helperReply)
                    Toggle("Login item", isOn: Binding(get: { model.loginItemState == "enabled" }, set: { model.toggleLoginItem($0) }))
                }
            }
            Button("Ping") { Task { await model.ping() } }
            Text(model.status).font(.footnote)
        }
        .padding()
        .frame(width: 520)
    }
}

struct SettingsView: View {
    @Environment(LabModel.self) private var model

    var body: some View {
        TabView {
            Form { Text("Folder: \(model.bookmarkedPath ?? "none")") }.tabItem { Label("Files", systemImage: "folder") }
            Form { Text("Plug-ins: \(PlugInLoader.titles().joined(separator: ", "))") }.tabItem { Label("Plug-ins", systemImage: "puzzlepiece") }
        }
        .frame(width: 420, height: 160)
    }
}

/// Content of the programmatic NSPanel.
struct PanelContent: View {
    var body: some View { Text("Panel").padding() }
}
