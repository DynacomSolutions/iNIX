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
                Section(model.tr("settings.section.language")) {
                    LabeledContent {
                        LanguageDropdownMenu(language: $model.language)
                    } label: {
                        Text(model.tr("language.title"))
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    Text(model.tr("settings.language.hint"))
                        .font(.caption)
                        .foregroundStyle(.secondary)
                        .lineLimit(nil)
                        .fixedSize(horizontal: false, vertical: true)
                }

                Section(model.tr("settings.section.usb_setup")) {
                    LabeledContent {
                        StatusTextBadge(
                            text: model.hasPairingFile
                                ? model.tr("common.configured")
                                : model.tr("common.setup_required"),
                            tint: model.hasPairingFile ? .green : .orange
                        )
                    } label: {
                        Text(model.tr("settings.usb.companion_probe"))
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    SecureField(model.tr("settings.usb.passphrase"), text: $transferPassphrase)
                    Button(model.tr("settings.usb.import_button")) {
                        importingSetup = true
                        choosingFile = true
                    }
                    .disabled(transferPassphrase.isEmpty || model.configuring)
                    Text(model.tr("settings.usb.hint"))
                        .font(.caption)
                        .lineLimit(nil)
                        .fixedSize(horizontal: false, vertical: true)
                    if model.configuring { ProgressView() }
                    Text(model.statusBanner)
                        .font(.footnote)
                        .foregroundStyle(.secondary)
                        .lineLimit(nil)
                        .fixedSize(horizontal: false, vertical: true)
                }

                if model.hasPairingFile {
                    Section(model.tr("settings.section.tunnel")) {
                        TextField(model.tr("settings.tunnel.ipv4"), text: $model.tunnelAddress)
                            .keyboardType(.numbersAndPunctuation)
                            .textInputAutocapitalization(.never)
                            .autocorrectionDisabled()
                        Text(model.tr("settings.tunnel.hint"))
                            .font(.caption)
                            .lineLimit(nil)
                            .fixedSize(horizontal: false, vertical: true)
                        Button(model.tr("settings.tunnel.replace_pairing")) {
                            importingSetup = false
                            choosingFile = true
                        }
                        .disabled(model.configuring)
                    }
                    Section(model.tr("settings.section.account")) {
                        if model.signedIn {
                            Button(model.tr("settings.account.sign_out"), role: .destructive) {
                                Task { await model.signOut() }
                            }
                        } else {
                            if model.needsCode {
                                TextField(model.tr("settings.account.verification_code"), text: $code)
                                    .textContentType(.oneTimeCode)
                                    .keyboardType(.numberPad)
                            } else {
                                TextField(model.tr("settings.account.email"), text: $account)
                                    .textContentType(.username)
                                    .keyboardType(.emailAddress)
                                    .textInputAutocapitalization(.never)
                                    .autocorrectionDisabled()
                                SecureField(model.tr("settings.account.password"), text: $password)
                                    .textContentType(.password)
                            }
                            Button(
                                model.needsCode
                                    ? model.tr("settings.account.verify_code")
                                    : model.tr("settings.account.sign_in")
                            ) {
                                Task {
                                    await model.authenticate(name: account, password: password, code: code)
                                    password = ""
                                    code = ""
                                }
                            }
                            .disabled(model.configuring || (model.needsCode ? code.isEmpty : account.isEmpty || password.isEmpty))
                            if model.needsCode {
                                Button(model.tr("settings.account.cancel_verification"), role: .cancel) {
                                    Task { await model.signOut() }
                                }
                                .disabled(model.configuring)
                            }
                            Text(model.tr("settings.account.hint"))
                                .font(.caption)
                                .lineLimit(nil)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                    }
                }

                Section(model.tr("settings.section.anisette")) {
                    HStack {
                        TextField(model.tr("settings.anisette.placeholder"), text: $anisetteURLText)
                            .keyboardType(.URL)
                            .textInputAutocapitalization(.never)
                            .autocorrectionDisabled()
                            .onSubmit {
                                saveAnisetteURL()
                            }
                        Button(model.tr("common.save")) {
                            saveAnisetteURL()
                        }
                    }

                    if let message = anisetteValidationMessage {
                        Text(message)
                            .font(.caption)
                            .foregroundStyle(.red)
                            .lineLimit(nil)
                            .fixedSize(horizontal: false, vertical: true)
                    } else {
                        Text(
                            model.configuration.isAnisetteURLValid()
                                ? model.tr("settings.anisette.valid")
                                : model.tr("settings.anisette.invalid_hint")
                        )
                        .font(.caption)
                        .foregroundStyle(model.configuration.isAnisetteURLValid() ? Color.secondary : Color.red)
                        .lineLimit(nil)
                        .fixedSize(horizontal: false, vertical: true)
                    }
                }

                Section(model.tr("settings.section.refresh_policy")) {
                    LabeledContent(
                        model.tr("settings.policy.current_threshold"),
                        value: "\(Int(model.configuration.refreshBeforeExpiry))s"
                    )
                    Button(model.tr("settings.policy.use_default")) {
                        model.applyDefaultThreshold()
                        customThresholdText = String(Int(model.configuration.refreshBeforeExpiry))
                    }
                    .fixedSize(horizontal: false, vertical: true)
                    Button(model.tr("settings.policy.use_layer_a")) {
                        model.applyLayerATestThreshold()
                        customThresholdText = String(Int(model.configuration.refreshBeforeExpiry))
                    }
                    .fixedSize(horizontal: false, vertical: true)
                    HStack {
                        TextField(model.tr("settings.policy.custom_seconds"), text: $customThresholdText)
                            .keyboardType(.numberPad)
                        Button(model.tr("common.apply")) {
                            if let seconds = TimeInterval(customThresholdText), seconds >= 0 {
                                model.configuration.refreshBeforeExpiry = seconds
                            }
                        }
                    }
                }

                Section(model.tr("settings.section.live_container")) {
                    Toggle(
                        model.tr("settings.live_container.toggle"),
                        isOn: $model.configuration.liveContainerExportEnabled
                    )
                    Text(model.tr("settings.live_container.hint"))
                        .font(.caption)
                        .foregroundStyle(.secondary)
                        .lineLimit(nil)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            .navigationTitle(model.tr("settings.title"))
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
            anisetteValidationMessage = model.trf("settings.anisette.invalid_error", safe)
        }
    }
}
