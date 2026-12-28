import SwiftUI
import InixCompanionCore

@main
struct InixRefreshProbeApp: App {
    @State private var report: ProbeStatusReport?
    @State private var errorMessage: String?
    @Environment(\.openURL) private var openURL

    var body: some Scene {
        WindowGroup {
            NavigationStack {
                List {
                    Section("Embedded Provisioning Profile") {
                        if let report {
                            LabeledContent("Bundle ID", value: report.bundleIdentifier)
                            LabeledContent("Profile UUID", value: report.profileUUID)
                            if let teamID = report.teamIdentifier {
                                LabeledContent("Team ID", value: teamID)
                            }
                            LabeledContent(
                                "Created",
                                value: report.creationDate.formatted(date: .abbreviated, time: .shortened)
                            )
                            LabeledContent(
                                "Expires",
                                value: report.expirationDate.formatted(date: .abbreviated, time: .shortened)
                            )
                            LabeledContent(
                                "Remaining TTL",
                                value: SlotTracker.formatRemainingTTL(report.expirationDate.timeIntervalSinceNow)
                            )
                            LabeledContent("Data marker", value: report.dataMarker)
                        } else if let errorMessage {
                            Text(errorMessage)
                                .foregroundStyle(.red)
                        } else {
                            Text("Reading embedded.mobileprovision...")
                                .foregroundStyle(.secondary)
                        }
                    }

                    if let report {
                        Section("Layer A Verification") {
                            Text("Status JSON written to Documents/inix-refresh-probe-status.json")
                                .font(.caption)
                                .foregroundStyle(.secondary)
                            Button("Send Report to iNIX Companion") {
                                let callbackURL = CompanionURLRouter.url(for: .probeReport(report))
                                openURL(callbackURL)
                            }
                        }
                    }
                }
                .navigationTitle("InixRefreshProbe")
                .onAppear {
                    loadAndPersistReport()
                }
            }
        }
    }

    private func loadAndPersistReport() {
        guard let profileURL = Bundle.main.url(forResource: "embedded", withExtension: "mobileprovision") else {
            errorMessage = "embedded.mobileprovision not found in app bundle."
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
            errorMessage = "Failed to parse profile: \(error.localizedDescription)"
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
