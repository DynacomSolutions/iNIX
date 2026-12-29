import SwiftUI
import InixCompanionCore

@main
struct InixRefreshProbeApp: App {
    @State private var report: ProbeStatusReport?
    @State private var errorMessage: String?
    @State private var language: AppLanguage = AppLanguage.resolve(
        storedValue: UserDefaults.standard.string(forKey: AppLanguage.defaultsKey)
    )
    @Environment(\.openURL) private var openURL

    var body: some Scene {
        WindowGroup {
            NavigationStack {
                List {
                    Section(tr("probe.section.profile")) {
                        if let report {
                            let decision = RefreshPolicy.evaluate(
                                expiresAt: report.expirationDate,
                                now: Date(),
                                refreshBeforeExpiry: RefreshPolicyConstants.defaultRefreshBeforeExpiry
                            )
                            LabeledContent {
                                Text(CompanionLocalizer.statusLabel(for: decision, language: language))
                                    .font(.caption.weight(.semibold))
                                    .foregroundStyle(statusColor(for: decision))
                                    .padding(.horizontal, 8)
                                    .padding(.vertical, 3)
                                    .background(statusColor(for: decision).opacity(0.14), in: Capsule())
                            } label: {
                                Text(tr("probe.field.status"))
                                    .fixedSize(horizontal: false, vertical: true)
                            }
                            LabeledContent(tr("probe.field.bundle_id"), value: report.bundleIdentifier)
                            LabeledContent(tr("probe.field.profile_uuid"), value: report.profileUUID)
                            if let teamID = report.teamIdentifier {
                                LabeledContent(tr("probe.field.team_id"), value: teamID)
                            }
                            LabeledContent(
                                tr("probe.field.created"),
                                value: CompanionLocalizer.formatDate(report.creationDate, language: language)
                            )
                            LabeledContent(
                                tr("probe.field.expires"),
                                value: CompanionLocalizer.formatDate(report.expirationDate, language: language)
                            )
                            LabeledContent(
                                tr("probe.field.remaining_ttl"),
                                value: CompanionLocalizer.formatRemainingTTL(
                                    report.expirationDate.timeIntervalSinceNow,
                                    language: language
                                )
                            )
                            LabeledContent(tr("probe.field.data_marker"), value: report.dataMarker)
                        } else if let errorMessage {
                            Text(errorMessage)
                                .foregroundStyle(.red)
                                .lineLimit(nil)
                                .fixedSize(horizontal: false, vertical: true)
                        } else {
                            Text(tr("probe.reading"))
                                .foregroundStyle(.secondary)
                                .lineLimit(nil)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                    }

                    if let report {
                        Section(tr("probe.section.verification")) {
                            Text(tr("probe.json_path_hint"))
                                .font(.caption)
                                .foregroundStyle(.secondary)
                                .lineLimit(nil)
                                .fixedSize(horizontal: false, vertical: true)
                            Button(tr("probe.send_report")) {
                                let callbackURL = CompanionURLRouter.url(for: .probeReport(report))
                                openURL(callbackURL)
                            }
                            .fixedSize(horizontal: false, vertical: true)
                        }
                    }
                }
                .navigationTitle(tr("app.probe.title"))
                .toolbar {
                    ToolbarItem(placement: .topBarTrailing) {
                        Menu {
                            ForEach(AppLanguage.allCases) { option in
                                Button {
                                    language = option
                                    UserDefaults.standard.set(option.rawValue, forKey: AppLanguage.defaultsKey)
                                } label: {
                                    HStack {
                                        Text("\(option.flagEmoji) \(option.nativeDisplayName)")
                                        if option == language {
                                            Image(systemName: "checkmark")
                                        }
                                    }
                                }
                            }
                        } label: {
                            HStack(spacing: 4) {
                                Text(language.flagEmoji)
                                Image(systemName: "chevron.down")
                                    .font(.caption2.weight(.semibold))
                            }
                        }
                        .accessibilityLabel(tr("language.picker.accessibility"))
                    }
                }
                .onAppear {
                    language = AppLanguage.resolve(
                        storedValue: UserDefaults.standard.string(forKey: AppLanguage.defaultsKey)
                    )
                    loadAndPersistReport()
                }
            }
            .environment(\.locale, language.locale)
        }
    }

    private func tr(_ key: String) -> String {
        CompanionLocalizer.text(key, language: language)
    }

    private func statusColor(for decision: RefreshDecision) -> Color {
        switch decision {
        case .skip:
            return .green
        case .refreshDue:
            return .orange
        case .expired:
            return .red
        }
    }

    private func loadAndPersistReport() {
        guard let profileURL = Bundle.main.url(forResource: "embedded", withExtension: "mobileprovision") else {
            errorMessage = tr("probe.error.missing_profile")
            return
        }

        do {
            let profile = try ProvisioningProfileParser.parse(fileURL: profileURL)
            let marker = loadOrCreateDataMarker()
            let probeReport = ProbeStatusReport(
                bundleIdentifier: Bundle.main.bundleIdentifier ?? "dev.dynacom.inix.probe",
                profileUUID: profile.uuid,
                teamIdentifier: profile.primaryTeamIdentifier,
                creationDate: profile.creationDate,
                expirationDate: profile.expirationDate,
                recordedAt: Date(),
                dataMarker: marker
            )
            self.report = probeReport
            try writeStatusJSON(probeReport)
        } catch {
            errorMessage = CompanionLocalizer.format(
                "probe.error.parse_failed",
                language: language,
                error.localizedDescription
            )
        }
    }

    private func loadOrCreateDataMarker() -> String {
        let key = "dev.dynacom.inix.probe.dataMarker"
        if let existing = UserDefaults.standard.string(forKey: key), !existing.isEmpty {
            return existing
        }
        let created = "probe-\(UUID().uuidString)"
        UserDefaults.standard.set(created, forKey: key)
        return created
    }

    private func writeStatusJSON(_ report: ProbeStatusReport) throws {
        guard let documentsURL = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask).first else {
            return
        }
        let fileURL = documentsURL.appendingPathComponent("inix-refresh-probe-status.json")
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.prettyPrinted, .sortedKeys]
        encoder.dateEncodingStrategy = .iso8601
        let data = try encoder.encode(report)
        try data.write(to: fileURL, options: [.atomic])
    }
}
