import SwiftUI
import InixCompanionCore

struct DashboardView: View {
    @ObservedObject var model: CompanionAppModel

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
                        Text("No apps registered yet. Run the one-time USB bootstrap to pair this device and import your first app.")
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
                Text("Last error (rolled back): \(error)")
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
