import SwiftUI
import InixCompanionCore

struct SettingsView: View {
    @ObservedObject var model: CompanionAppModel
    @State private var anisetteURLText: String = ""
    @State private var anisetteValidationMessage: String?
    @State private var customThresholdText: String = ""

    var body: some View {
        NavigationStack {
            Form {
                Section("Self-Hosted Anisette Server") {
                    HStack {
                        TextField("https://anisette.example.com", text: $anisetteURLText)
                            .keyboardType(.URL)
                            .textInputAutocapitalization(.never)
                            .autocorrectionDisabled()
                            .onSubmit {
                                saveAnisetteURL()
                            }
                        Button("Save") {
                            saveAnisetteURL()
                        }
                    }

                    if let message = anisetteValidationMessage {
                        Text(message)
                            .font(.caption)
                            .foregroundStyle(.red)
                    } else {
                        Text(
                            model.configuration.isAnisetteURLValid()
                                ? "Valid URL configured (no SaaS lock-in)."
                                : "Enter an HTTPS URL (or HTTP localhost for testing). Placeholder .invalid hosts and embedded credentials are rejected."
                        )
                        .font(.caption)
                        .foregroundStyle(model.configuration.isAnisetteURLValid() ? Color.secondary : Color.red)
                    }
                }

                Section("Device Pairing File") {
                    TextField("Path to stored pairing file", text: $model.pairingFilePath)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                    LabeledContent("Status", value: model.hasPairingFile ? "Found" : "Missing")
                    Button("Import Pairing File from Current Path") {
                        let trimmed = model.pairingFilePath.trimmingCharacters(in: .whitespacesAndNewlines)
                        guard !trimmed.isEmpty else { return }
                        _ = model.importPairingFile(from: URL(fileURLWithPath: trimmed))
                    }
                    Text("Used with the local loopback tunnel so refresh works while travelling without a PC or Mac.")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }

                Section("Refresh Policy") {
                    LabeledContent(
                        "Current threshold",
                        value: "\(Int(model.configuration.refreshBeforeExpiry))s"
                    )
                    Button("Use Default (24h = 86400s)") {
                        model.applyDefaultThreshold()
                        customThresholdText = String(Int(model.configuration.refreshBeforeExpiry))
                    }
                    Button("Use Layer A Test Override (6d 23h 55m = 604500s)") {
                        model.applyLayerATestThreshold()
                        customThresholdText = String(Int(model.configuration.refreshBeforeExpiry))
                    }
                    HStack {
                        TextField("Custom seconds", text: $customThresholdText)
                            .keyboardType(.numberPad)
                        Button("Apply") {
                            if let seconds = TimeInterval(customThresholdText), seconds >= 0 {
                                model.configuration.refreshBeforeExpiry = seconds
                            }
                        }
                    }
                }

                Section("Optional LiveContainer Mode") {
                    Toggle("Export LiveContainer-compatible .ipa", isOn: $model.configuration.liveContainerExportEnabled)
                    Text("Hosts extra apps inside LiveContainer to stay under the free Personal Team 3-app ceiling.")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }
            }
            .navigationTitle("Settings")
            .onAppear {
                anisetteURLText = model.configuration.anisetteURL.absoluteString
                customThresholdText = String(Int(model.configuration.refreshBeforeExpiry))
            }
        }
    }

    private func saveAnisetteURL() {
        let accepted = model.updateAnisetteURL(anisetteURLText)
        if accepted {
            anisetteValidationMessage = nil
        } else {
            let safe = RefreshConfiguration.redactedURLDescription(anisetteURLText)
            anisetteValidationMessage = "Invalid Anisette URL (\(safe)). Use HTTPS without credentials or .invalid hosts."
        }
    }
}
