import SwiftUI
import UniformTypeIdentifiers
import InixCompanionCore

struct SettingsView: View {
    @ObservedObject var model: CompanionAppModel
    @State private var anisetteURLText: String = ""
    @State private var anisetteValidationMessage: String?
    @State private var customThresholdText: String = ""

    @State private var choosingFile = false
    @State private var importingSetup = true
    @State private var transferPassphrase = ""
    @State private var account = ""
    @State private var password = ""
    @State private var code = ""

    var body: some View {
        NavigationStack {
            Form {
                Section("USB Setup") {
                    LabeledContent("Companion and probe", value: model.hasPairingFile ? "Configured" : "Setup required")
                    SecureField("Transfer passphrase", text: $transferPassphrase)
                    Button("Import encrypted setup") {
                        importingSetup = true
                        choosingFile = true
                    }
                    .disabled(transferPassphrase.isEmpty || model.configuring)
                    Text("Enter the passphrase you chose on the computer, then select iNIX.inixsetup in Files.")
                        .font(.caption)
                    if model.configuring { ProgressView() }
                    Text(model.statusBanner).font(.footnote).foregroundStyle(.secondary)
                }

                if model.hasPairingFile {
                    Section("Local tunnel") {
                        TextField("Device IPv4 address", text: $model.tunnelAddress)
                            .keyboardType(.numbersAndPunctuation)
                            .textInputAutocapitalization(.never)
                            .autocorrectionDisabled()
                        Text("Start the local VPN and enter the device address from its configuration. Keep it connected during refresh.")
                            .font(.caption)
                        Button("Replace device pairing record") {
                            importingSetup = false
                            choosingFile = true
                        }
                        .disabled(model.configuring)
                    }
                    Section("Apple Account") {
                        if model.signedIn {
                            Button("Sign out", role: .destructive) { Task { await model.signOut() } }
                        } else {
                            if model.needsCode {
                                TextField("Verification code", text: $code)
                                    .textContentType(.oneTimeCode)
                                    .keyboardType(.numberPad)
                            } else {
                                TextField("Apple Account", text: $account)
                                    .textContentType(.username)
                                    .keyboardType(.emailAddress)
                                    .textInputAutocapitalization(.never)
                                    .autocorrectionDisabled()
                                SecureField("Password", text: $password)
                                    .textContentType(.password)
                            }
                            Button(model.needsCode ? "Verify code" : "Sign in") {
                                Task {
                                    await model.authenticate(name: account, password: password, code: code)
                                    password = ""
                                    code = ""
                                }
                            }
                            .disabled(model.configuring || (model.needsCode ? code.isEmpty : account.isEmpty || password.isEmpty))
                            if model.needsCode {
                                Button("Cancel verification", role: .cancel) { Task { await model.signOut() } }
                                    .disabled(model.configuring)
                            }
                            Text("Use the same account as the USB setup. The device Keychain stores the password for background renewal. Sign out to remove it.")
                                .font(.caption)
                        }
                    }
                }

                Section("Anisette Server") {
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
                                ? "Valid URL configured."
                                : "Enter an HTTPS URL (or HTTP localhost for testing). Placeholder .invalid hosts and embedded credentials are rejected."
                        )
                        .font(.caption)
                        .foregroundStyle(model.configuration.isAnisetteURLValid() ? Color.secondary : Color.red)
                    }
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
                        Text("Hosts extra apps inside LiveContainer to stay under the Personal Team app ceiling.")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }
            }
            .navigationTitle("Settings")
            .fileImporter(isPresented: $choosingFile, allowedContentTypes: [.data]) { result in
                guard case .success(let url) = result else { return }
                Task {
                    await model.importUSBFile(url, passphrase: importingSetup ? transferPassphrase : nil)
                    transferPassphrase = ""
                    anisetteURLText = model.configuration.anisetteURL.absoluteString
                }
            }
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
