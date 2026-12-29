import SwiftUI
import InixCompanionCore

struct DashboardView: View {
    @ObservedObject var model: CompanionAppModel
    @State private var showingRegisterSheet = false

    var body: some View {
        NavigationStack {
            List {
                Section(model.tr("dashboard.section.slots")) {
                    let summary = model.slotSummary
                    LabeledContent(
                        model.tr("dashboard.slots.active_apps"),
                        value: "\(summary.activeAppsUsed) / \(summary.activeAppsLimit)"
                    )
                    LabeledContent(
                        model.tr("dashboard.slots.app_ids"),
                        value: "\(summary.appIDsUsed) / \(summary.appIDsLimit)"
                    )
                    if summary.liveContainerApps > 0 {
                        LabeledContent(
                            model.tr("dashboard.slots.live_container"),
                            value: "\(summary.liveContainerApps)"
                        )
                    }
                    LabeledContent {
                        StatusTextBadge(
                            text: model.hasPairingFile ? model.tr("common.configured") : model.tr("common.missing"),
                            tint: model.hasPairingFile ? .green : .red
                        )
                    } label: {
                        Text(model.tr("dashboard.slots.pairing_file"))
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    LabeledContent(
                        model.tr("dashboard.slots.renewal_threshold"),
                        value: CompanionLocalizer.formatRemainingTTL(
                            model.configuration.refreshBeforeExpiry,
                            language: model.language
                        )
                    )
                }

                Section(model.tr("dashboard.section.status")) {
                    Text(model.statusBanner)
                        .font(.footnote)
                        .foregroundStyle(.secondary)
                        .lineLimit(nil)
                        .fixedSize(horizontal: false, vertical: true)

                    Button {
                        Task {
                            await model.refreshAll(force: true)
                        }
                    } label: {
                        Label(
                            model.isRefreshing
                                ? model.tr("dashboard.action.refreshing")
                                : model.tr("dashboard.action.refresh_all"),
                            systemImage: "arrow.clockwise"
                        )
                        .fixedSize(horizontal: false, vertical: true)
                    }
                    .disabled(model.isRefreshing)
                }

                Section(model.tr("dashboard.section.installed_apps")) {
                    if model.apps.isEmpty {
                        Text(model.tr("dashboard.empty_apps"))
                            .font(.footnote)
                            .foregroundStyle(.secondary)
                            .lineLimit(nil)
                            .fixedSize(horizontal: false, vertical: true)
                    } else {
                        ForEach(model.apps) { app in
                            AppRowView(
                                app: app,
                                refreshBeforeExpiry: model.configuration.refreshBeforeExpiry,
                                language: model.language
                            )
                        }
                    }
                    Button {
                        showingRegisterSheet = true
                    } label: {
                        Label(model.tr("dashboard.action.add_app"), systemImage: "plus.circle")
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }

                if let probe = model.lastProbeReport {
                    Section(model.tr("dashboard.section.probe_report")) {
                        LabeledContent(model.tr("dashboard.probe.bundle_id"), value: probe.bundleIdentifier)
                        LabeledContent(model.tr("dashboard.probe.profile_uuid"), value: probe.profileUUID)
                        LabeledContent(
                            model.tr("dashboard.probe.expires"),
                            value: CompanionLocalizer.formatDate(probe.expirationDate, language: model.language)
                        )
                        if probe.untrustedExternalInput {
                            LabeledContent(
                                model.tr("dashboard.probe.provenance"),
                                value: model.tr("dashboard.probe.provenance_untrusted")
                            )
                        }
                        if !probe.dataMarker.isEmpty {
                            LabeledContent(model.tr("dashboard.probe.data_marker"), value: probe.dataMarker)
                        }
                    }
                }
            }
            .navigationTitle(model.tr("app.companion.title"))
            .toolbar {
                ToolbarItem(placement: .topBarLeading) {
                    LanguageDropdownMenu(language: $model.language)
                }
                ToolbarItem(placement: .topBarTrailing) {
                    Button {
                        showingRegisterSheet = true
                    } label: {
                        Image(systemName: "plus")
                    }
                    .accessibilityLabel(model.tr("dashboard.action.add_app"))
                }
            }
            .sheet(isPresented: $showingRegisterSheet) {
                RegisterAppSheet(model: model)
            }
        }
    }
}

private struct RegisterAppSheet: View {
    @ObservedObject var model: CompanionAppModel
    @Environment(\.dismiss) private var dismiss

    @State private var bundleIdentifier = ""
    @State private var displayName = ""
    @State private var teamIdentifier = ""
    @State private var profileUUID = ""
    @State private var expiresAt = Date().addingTimeInterval(RefreshPolicyConstants.freeTeamProfileLifetime)
    @State private var usesLiveContainer = false
    @State private var validationError: String?

    var body: some View {
        NavigationStack {
            Form {
                Section(model.tr("register.section.identity")) {
                    TextField(model.tr("register.field.bundle_id"), text: $bundleIdentifier)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                    TextField(model.tr("register.field.display_name"), text: $displayName)
                    TextField(model.tr("register.field.team_id"), text: $teamIdentifier)
                        .textInputAutocapitalization(.characters)
                        .autocorrectionDisabled()
                    TextField(model.tr("register.field.profile_uuid"), text: $profileUUID)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                }

                Section(model.tr("register.section.expiry_mode")) {
                    DatePicker(model.tr("register.field.expires_at"), selection: $expiresAt)
                    Toggle(model.tr("register.field.live_container"), isOn: $usesLiveContainer)
                }

                if let validationError {
                    Section {
                        Text(validationError)
                            .font(.caption)
                            .foregroundStyle(.red)
                            .lineLimit(nil)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
            }
            .navigationTitle(model.tr("register.title"))
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button(model.tr("common.cancel")) { dismiss() }
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button(model.tr("common.save")) {
                        let accepted = model.registerApp(
                            bundleIdentifier: bundleIdentifier.trimmingCharacters(in: .whitespacesAndNewlines),
                            displayName: displayName.trimmingCharacters(in: .whitespacesAndNewlines),
                            teamIdentifier: teamIdentifier.trimmingCharacters(in: .whitespacesAndNewlines),
                            profileUUID: profileUUID.trimmingCharacters(in: .whitespacesAndNewlines),
                            expiresAt: expiresAt,
                            usesLiveContainer: usesLiveContainer
                        )
                        if accepted {
                            dismiss()
                        } else {
                            validationError = model.statusBanner
                        }
                    }
                }
            }
        }
    }
}

private struct AppRowView: View {
    let app: ManagedAppRecord
    let refreshBeforeExpiry: TimeInterval
    let language: AppLanguage

    var body: some View {
        let now = Date()
        let decision = RefreshPolicy.evaluate(
            expiresAt: app.expiresAt,
            now: now,
            refreshBeforeExpiry: refreshBeforeExpiry
        )
        VStack(alignment: .leading, spacing: 6) {
            HStack(alignment: .top, spacing: 8) {
                Text(app.displayName)
                    .font(.headline)
                    .lineLimit(nil)
                    .fixedSize(horizontal: false, vertical: true)
                Spacer(minLength: 8)
                StatusTextBadge(
                    text: CompanionLocalizer.statusLabel(for: decision, language: language),
                    tint: statusColor(for: decision)
                )
            }

            Text(app.bundleIdentifier)
                .font(.caption)
                .foregroundStyle(.secondary)
                .lineLimit(nil)
                .fixedSize(horizontal: false, vertical: true)

            HStack(alignment: .firstTextBaseline, spacing: 8) {
                Text(
                    CompanionLocalizer.format(
                        "row.ttl_format",
                        language: language,
                        CompanionLocalizer.formatRemainingTTL(app.remainingTTL(at: now), language: language)
                    )
                )
                .fixedSize(horizontal: false, vertical: true)
                Spacer(minLength: 8)
                Text(
                    CompanionLocalizer.text(
                        app.usesLiveContainer ? "row.mode.live_container" : "row.mode.native",
                        language: language
                    )
                )
                .fixedSize(horizontal: false, vertical: true)
            }
            .font(.caption2)
            .foregroundStyle(.secondary)

            if let error = app.lastRefreshError {
                let rollbackLabel = CompanionLocalizer.text(
                    (app.lastRollbackVerified == true) ? "row.rollback.verified" : "row.rollback.unverified",
                    language: language
                )
                Text(CompanionLocalizer.format("row.last_error_format", language: language, rollbackLabel, error))
                    .font(.caption2)
                    .foregroundStyle(.red)
                    .lineLimit(nil)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .padding(.vertical, 3)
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
}
