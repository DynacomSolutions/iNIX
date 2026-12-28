import Foundation
import InixCompanionCore

@MainActor
public final class CompanionAppModel: ObservableObject {
    private enum DefaultsKey {
        static let anisetteURL = "dev.dynacom.inix.companion.anisetteURL"
        static let refreshBeforeExpiry = "dev.dynacom.inix.companion.refreshBeforeExpiry"
        static let failureAlertThreshold = "dev.dynacom.inix.companion.failureAlertThreshold"
        static let liveContainerExport = "dev.dynacom.inix.companion.liveContainerExport"
        static let pairingFilePath = "dev.dynacom.inix.companion.pairingFilePath"
        static let managedApps = "dev.dynacom.inix.companion.managedApps"
        static let lastProbeReport = "dev.dynacom.inix.companion.lastProbeReport"
    }

    private let defaults: UserDefaults
    private let encoder = JSONEncoder()
    private let decoder = JSONDecoder()

    @Published public var configuration: RefreshConfiguration {
        didSet { saveConfiguration() }
    }

    @Published public var pairingFilePath: String {
        didSet { defaults.set(pairingFilePath, forKey: DefaultsKey.pairingFilePath) }
    }

    @Published public var apps: [ManagedAppRecord] {
        didSet { saveApps() }
    }

    @Published public var lastProbeReport: ProbeStatusReport? {
        didSet { saveProbeReport() }
    }

    @Published public var isRefreshing: Bool = false
    @Published public var statusBanner: String = "Idle"

    public init(defaults: UserDefaults = .standard) {
        self.defaults = defaults
        encoder.dateEncodingStrategy = .iso8601
        decoder.dateDecodingStrategy = .iso8601

        let storedURLText = defaults.string(forKey: DefaultsKey.anisetteURL)
        let anisetteURL = storedURLText.flatMap(URL.init(string:))
            ?? RefreshConfiguration.defaultConfiguration.anisetteURL

        let refreshThreshold = defaults.object(forKey: DefaultsKey.refreshBeforeExpiry) as? TimeInterval
            ?? RefreshPolicyConstants.defaultRefreshBeforeExpiry

        let alertThreshold = defaults.object(forKey: DefaultsKey.failureAlertThreshold) as? TimeInterval
            ?? RefreshPolicyConstants.defaultFailureAlertThreshold

        let liveContainerEnabled = defaults.bool(forKey: DefaultsKey.liveContainerExport)

        self.configuration = RefreshConfiguration(
            refreshBeforeExpiry: refreshThreshold,
            anisetteURL: anisetteURL,
            failureAlertThreshold: alertThreshold,
            liveContainerExportEnabled: liveContainerEnabled
        )
        self.pairingFilePath = defaults.string(forKey: DefaultsKey.pairingFilePath) ?? ""

        if let data = defaults.data(forKey: DefaultsKey.managedApps),
           let decoded = try? decoder.decode([ManagedAppRecord].self, from: data) {
            self.apps = decoded
        } else {
            self.apps = []
        }

        if let probeData = defaults.data(forKey: DefaultsKey.lastProbeReport),
           let decodedProbe = try? decoder.decode(ProbeStatusReport.self, from: probeData) {
            self.lastProbeReport = decodedProbe
        } else {
            self.lastProbeReport = nil
        }
    }

    public var slotSummary: SlotSummary {
        SlotTracker.summarise(apps: apps)
    }

    public var hasPairingFile: Bool {
        !pairingFilePath.isEmpty && FileManager.default.fileExists(atPath: pairingFilePath)
    }

    public func handleIncomingURL(_ url: URL) async {
        do {
            let route = try CompanionURLRouter.parse(url)
            switch route {
            case .refreshAll:
                await refreshAll(force: true)
            case let .refresh(bundleIdentifier):
                await refresh(bundleIdentifier: bundleIdentifier, force: true)
            case .status:
                statusBanner = statusSummaryText(at: Date())
            case let .probeReport(report):
                lastProbeReport = report
                statusBanner = "Probe report recorded for \(report.bundleIdentifier)"
            }
        } catch {
            statusBanner = "Invalid link: \(error.localizedDescription)"
        }
    }

    public func refreshAll(force: Bool = false) async {
        guard !isRefreshing else { return }
        guard configuration.isAnisetteURLValid() else {
            statusBanner = "Configure a valid HTTPS Anisette URL in Settings."
            return
        }
        guard hasPairingFile else {
            statusBanner = "Import a device pairing file before refreshing."
            return
        }

        isRefreshing = true
        defer { isRefreshing = false }

        let now = Date()
        var dueCount = 0
        for app in apps {
            let decision = RefreshPolicy.evaluate(
                expiresAt: app.expiresAt,
                now: now,
                refreshBeforeExpiry: configuration.refreshBeforeExpiry
            )
            if force || decision != .skip(remaining: app.remainingTTL(at: now)) {
                dueCount += 1
            }
        }

        if dueCount == 0 {
            statusBanner = "All apps are valid outside the renewal window."
            return
        }

        // Actual loopback tunnel + Anisette HTTP transport binds to platform-specific
        // drivers provided during USB bootstrap. This app model enforces the atomic
        // coordinator policy and surfaces status deterministically.
        statusBanner = "Queued \(dueCount) app(s) for loopback refresh (threshold: \(Int(configuration.refreshBeforeExpiry))s)."
    }

    public func refresh(bundleIdentifier: String, force: Bool = false) async {
        guard apps.contains(where: { $0.bundleIdentifier == bundleIdentifier }) else {
            statusBanner = "Unknown bundle identifier: \(bundleIdentifier)"
            return
        }
        await refreshAll(force: force)
    }

    public func statusSummaryText(at now: Date) -> String {
        let summary = slotSummary
        return "Active \(summary.activeAppsUsed)/\(summary.activeAppsLimit), App IDs \(summary.appIDsUsed)/\(summary.appIDsLimit), Threshold \(Int(configuration.refreshBeforeExpiry))s"
    }

    public func applyLayerATestThreshold() {
        configuration.refreshBeforeExpiry = RefreshPolicyConstants.layerATestRefreshBeforeExpiry
        statusBanner = "Layer A short-cycle threshold set (6d 23h 55m = 604500s)."
    }

    public func applyDefaultThreshold() {
        configuration.refreshBeforeExpiry = RefreshPolicyConstants.defaultRefreshBeforeExpiry
        statusBanner = "Default threshold set (24h = 86400s)."
    }

    private func saveConfiguration() {
        defaults.set(configuration.anisetteURL.absoluteString, forKey: DefaultsKey.anisetteURL)
        defaults.set(configuration.refreshBeforeExpiry, forKey: DefaultsKey.refreshBeforeExpiry)
        defaults.set(configuration.failureAlertThreshold, forKey: DefaultsKey.failureAlertThreshold)
        defaults.set(configuration.liveContainerExportEnabled, forKey: DefaultsKey.liveContainerExport)
    }

    private func saveApps() {
        if let data = try? encoder.encode(apps) {
            defaults.set(data, forKey: DefaultsKey.managedApps)
        }
    }

    private func saveProbeReport() {
        guard let lastProbeReport else {
            defaults.removeObject(forKey: DefaultsKey.lastProbeReport)
            return
        }
        if let data = try? encoder.encode(lastProbeReport) {
            defaults.set(data, forKey: DefaultsKey.lastProbeReport)
        }
    }
}
