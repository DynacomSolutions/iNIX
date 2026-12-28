import SwiftUI
import InixCompanionCore

struct DashboardView: View {
    @ObservedObject var model: CompanionAppModel
    @State private var showingRegisterSheet = false

    var body: some View {
        NavigationStack {
            List {
                Section("Personal Team Slots") {
                    let summary = model.slotSummary
                    LabeledContent("Active apps", value: "\(summary.activeAppsUsed) / \(summary.activeAppsLimit)")
                    LabeledContent("App IDs (7-day window)", value: "\(summary.appIDsUsed) / \(summary.appIDsLimit)")
                    if summary.liveContainerApps > 0 {
                        LabeledContent("LiveContainer hosted", value: "\(summary.liveContainerApps)")
                    }
                    LabeledContent("Pairing file", value: model.hasPairingFile ? "Configured" : "Missing")
                    LabeledContent(
                        "Renewal threshold",
                        value: SlotTracker.formatRemainingTTL(model.configuration.refreshBeforeExpiry)
                    )
                }

                Section("Status") {
                    Text(model.statusBanner)
                        .font(.footnote)
                        .foregroundStyle(.secondary)

                    Button {
                        Task {
                            await model.refreshAll(force: true)
                        }
                    } label: {
                        Label(
                            model.isRefreshing ? "Refreshing..." : "Refresh All Apps",
                            systemImage: "arrow.clockwise"
                        )
                    }
                    .disabled(model.isRefreshing)
                }

                Section("Installed Apps") {
                    if model.apps.isEmpty {
                        Text("No managed apps registered. Tap Add App to register one after pairing this device.")
                            .font(.footnote)
                            .foregroundStyle(.secondary)
                    } else {
                        ForEach(model.apps) { app in
                            AppRowView(
                                app: app,
                                refreshBeforeExpiry: model.configuration.refreshBeforeExpiry
                            )
                        }
                    }
                    Button {
                        showingRegisterSheet = true
                    } label: {
                        Label("Add App", systemImage: "plus.circle")
                    }
                }

                if let probe = model.lastProbeReport {
                    Section("Last Probe Report") {
                        LabeledContent("Bundle ID", value: probe.bundleIdentifier)
                        LabeledContent("Profile UUID", value: probe.profileUUID)
                        LabeledContent("Expires", value: probe.expirationDate.formatted(date: .abbreviated, time: .shortened))
                        if probe.untrustedExternalInput {
                            LabeledContent("Provenance", value: "Untrusted external URL")
                        }
                        if !probe.dataMarker.isEmpty {
                            LabeledContent("Data marker", value: probe.dataMarker)
                        }
                    }
                }
            }
            .navigationTitle("iNIX Companion")
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    Button {
                        showingRegisterSheet = true
                    } label: {
                        Image(systemName: "plus")
                    }
                    .accessibilityLabel("Add App")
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
                Section("App Identity") {
                    TextField("Bundle ID (e.g. dev.example.app)", text: $bundleIdentifier)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                    TextField("Display name", text: $displayName)
                    TextField("Team identifier", text: $teamIdentifier)
                        .textInputAutocapitalization(.characters)
                        .autocorrectionDisabled()
                    TextField("Profile UUID", text: $profileUUID)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                }

                Section("Expiry & Mode") {
                    DatePicker("Expires at", selection: $expiresAt)
                    Toggle("Hosted in LiveContainer", isOn: $usesLiveContainer)
                }

                if let validationError {
                    Section {
                        Text(validationError)
                            .font(.caption)
                            .foregroundStyle(.red)
                    }
                }
            }
            .navigationTitle("Register App")
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Cancel") { dismiss() }
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Save") {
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

    var body: some View {
        let now = Date()
        let decision = RefreshPolicy.evaluate(
            expiresAt: app.expiresAt,
            now: now,
            refreshBeforeExpiry: refreshBeforeExpiry
        )
        VStack(alignment: .leading, spacing: 4) {
            HStack {
                Text(app.displayName)
                    .font(.headline)
                Spacer()
                Text(statusText(for: decision))
                    .font(.caption.weight(.semibold))
                    .foregroundStyle(statusColor(for: decision))
            }

            Text(app.bundleIdentifier)
                .font(.caption)
                .foregroundStyle(.secondary)

            HStack {
                Text("TTL: \(SlotTracker.formatRemainingTTL(app.remainingTTL(at: now)))")
                Spacer()
                if app.usesLiveContainer {
                    Text("LiveContainer export")
                } else {
                    Text("Native slot")
                }
            }
            .font(.caption2)
            .foregroundStyle(.secondary)

            if let error = app.lastRefreshError {
                let rollbackLabel = (app.lastRollbackVerified == true)
                    ? "rolled back"
                    : "failed (rollback unverified)"
                Text("Last error (\(rollbackLabel)): \(error)")
                    .font(.caption2)
                    .foregroundStyle(.red)
            }
        }
        .padding(.vertical, 2)
    }

    private func statusText(for decision: RefreshDecision) -> String {
        switch decision {
        case .skip:
            return "Valid"
        case .refreshDue:
            return "Due"
        case .expired:
            return "Expired"
        }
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
