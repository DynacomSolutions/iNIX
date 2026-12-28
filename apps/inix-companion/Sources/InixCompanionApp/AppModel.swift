import Foundation
import InixCompanionCore

/// Thread-safe `Sendable` box for reading persisted settings without capturing
/// non-`Sendable` `UserDefaults` across concurrency boundaries.
private final class SendableDefaultsBox: @unchecked Sendable {
    private let defaults: UserDefaults

    init(_ defaults: UserDefaults) {
        self.defaults = defaults
    }

    func string(forKey key: String) -> String? {
        defaults.string(forKey: key)
    }

    func object(forKey key: String) -> Any? {
        defaults.object(forKey: key)
    }

    func bool(forKey key: String) -> Bool {
        defaults.bool(forKey: key)
    }
}

@MainActor
public final class CompanionAppModel: ObservableObject {
    private enum DefaultsKey {
        static let anisetteURL = "dev.dynacom.inix.companion.anisetteURL"
        static let refreshBeforeExpiry = "dev.dynacom.inix.companion.refreshBeforeExpiry"
        static let failureAlertThreshold = "dev.dynacom.inix.companion.failureAlertThreshold"
        static let liveContainerExport = "dev.dynacom.inix.companion.liveContainerExport"
        static let pairingFilePath = "dev.dynacom.inix.companion.pairingFilePath"
        static let lastProbeReport = "dev.dynacom.inix.companion.lastProbeReport"
    }

    private let defaults: UserDefaults
    private let repository: AppStoreRepository
    private let coordinator: LoopbackRefreshCoordinator
    private let notifier: UserNotificationFailureNotifier
    private let encoder = JSONEncoder()
    private let decoder = JSONDecoder()

    @Published public var configuration: RefreshConfiguration {
        didSet { saveConfiguration() }
    }

    @Published public var pairingFilePath: String {
        didSet { defaults.set(pairingFilePath, forKey: DefaultsKey.pairingFilePath) }
    }

    @Published public var apps: [ManagedAppRecord] = []

    @Published public var lastProbeReport: ProbeStatusReport? {
        didSet { saveProbeReport() }
    }

    @Published public var isRefreshing: Bool = false
    @Published public var statusBanner: String = "Idle"

    public init(
        defaults: UserDefaults = .standard,
        repository: AppStoreRepository? = nil,
        bridge: (AnisetteClient & DeveloperServicesClient & AppResigner & SignatureVerifier & LoopbackInstaller)? = nil
    ) {
        self.defaults = defaults
        let concreteRepo = repository ?? FileBackedAppStoreRepository()
        self.repository = concreteRepo
        let concreteNotifier = UserNotificationFailureNotifier()
        self.notifier = concreteNotifier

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

        let initialConfig = RefreshConfiguration(
            refreshBeforeExpiry: refreshThreshold,
            anisetteURL: anisetteURL,
            failureAlertThreshold: alertThreshold,
            liveContainerExportEnabled: liveContainerEnabled
        )
        let initialPairingPath = defaults.string(forKey: DefaultsKey.pairingFilePath) ?? ""

        self.configuration = initialConfig
        self.pairingFilePath = initialPairingPath
        self.apps = concreteRepo.loadApps()

        if let probeData = defaults.data(forKey: DefaultsKey.lastProbeReport),
           let decodedProbe = try? decoder.decode(ProbeStatusReport.self, from: probeData) {
            self.lastProbeReport = decodedProbe
        } else {
            self.lastProbeReport = nil
        }

        let defaultsBox = SendableDefaultsBox(defaults)

        let concreteBridge = bridge ?? LoopbackRefreshBridge(
            pairingFileURLProvider: {
                let path = defaultsBox.string(forKey: DefaultsKey.pairingFilePath) ?? ""
                return path.isEmpty ? nil : URL(fileURLWithPath: path)
            }
        )

        self.coordinator = LoopbackRefreshCoordinator(
            anisetteClient: concreteBridge,
            developerServices: concreteBridge,
            resigner: concreteBridge,
            verifier: concreteBridge,
            installer: concreteBridge,
            repository: concreteRepo,
            notifier: concreteNotifier,
            configurationProvider: {
                let stored = defaultsBox.string(forKey: DefaultsKey.anisetteURL)
                let url = stored.flatMap(URL.init(string:)) ?? RefreshConfiguration.defaultConfiguration.anisetteURL
                let refresh = defaultsBox.object(forKey: DefaultsKey.refreshBeforeExpiry) as? TimeInterval
                    ?? RefreshPolicyConstants.defaultRefreshBeforeExpiry
                let alert = defaultsBox.object(forKey: DefaultsKey.failureAlertThreshold) as? TimeInterval
                    ?? RefreshPolicyConstants.defaultFailureAlertThreshold
                let live = defaultsBox.bool(forKey: DefaultsKey.liveContainerExport)
                return RefreshConfiguration(
                    refreshBeforeExpiry: refresh,
                    anisetteURL: url,
                    failureAlertThreshold: alert,
                    liveContainerExportEnabled: live
                )
            },
            pairingFileAvailable: {
                let path = defaultsBox.string(forKey: DefaultsKey.pairingFilePath) ?? ""
                return !path.isEmpty && FileManager.default.fileExists(atPath: path)
            }
        )
    }

    public var slotSummary: SlotSummary {
        SlotTracker.summarise(apps: apps)
    }

    public var hasPairingFile: Bool {
        !pairingFilePath.isEmpty && FileManager.default.fileExists(atPath: pairingFilePath)
    }

    public func requestNotificationPermission() async {
        await notifier.requestAuthorizationIfNeeded()
    }

    /// Validates and saves a user-entered Anisette server URL.
    /// Returns `true` if accepted and persisted; `false` with an error banner otherwise.
    @discardableResult
    public func updateAnisetteURL(_ rawText: String) -> Bool {
        let trimmed = rawText.trimmingCharacters(in: .whitespacesAndNewlines)
        guard let url = URL(string: trimmed),
              RefreshConfiguration.validateAnisetteURL(url, allowInsecureLocalhost: configuration.allowInsecureLocalhost) else {
            let safe = RefreshConfiguration.redactedURLDescription(trimmed)
            statusBanner = "Rejected Anisette URL (\(safe)). Enter a valid HTTPS URL (no credentials or .invalid hosts)."
            return false
        }
        configuration.anisetteURL = url
        statusBanner = "Saved Anisette URL: \(RefreshConfiguration.redactedURLDescription(url.absoluteString))"
        return true
    }

    /// Atomically copies a device pairing file into Application Support and records its path.
    /// Safe when re-importing the same path and preserves any existing pairing file if copying fails.
    @discardableResult
    public func importPairingFile(from sourceURL: URL) -> Bool {
        let fm = FileManager.default
        guard fm.fileExists(atPath: sourceURL.path) else {
            statusBanner = "Pairing file not found."
            return false
        }
        let base = fm.urls(for: .applicationSupportDirectory, in: .userDomainMask).first
            ?? fm.temporaryDirectory
        let destDir = base.appendingPathComponent("InixCompanion", isDirectory: true)
        let destURL = destDir.appendingPathComponent("device-pairing.plist")

        if sourceURL.standardizedFileURL == destURL.standardizedFileURL {
            pairingFilePath = destURL.path
            statusBanner = "Pairing file is already imported."
            return true
        }

        let tempURL = destDir.appendingPathComponent("device-pairing.plist.tmp-\(UUID().uuidString)")
        do {
            try fm.createDirectory(at: destDir, withIntermediateDirectories: true)
            let data = try Data(contentsOf: sourceURL)
            try data.write(to: tempURL, options: [.atomic])
            if fm.fileExists(atPath: destURL.path) {
                _ = try fm.replaceItemAt(destURL, withItemAt: tempURL)
            } else {
                try fm.moveItem(at: tempURL, to: destURL)
            }
            pairingFilePath = destURL.path
            statusBanner = "Imported device pairing file."
            return true
        } catch {
            try? fm.removeItem(at: tempURL)
            statusBanner = "Failed to import pairing file: \(error.localizedDescription)"
            return false
        }
    }

    /// Registers a managed app in the file-backed repository after validating its bundle ID and team ID.
    @discardableResult
    public func registerApp(
        bundleIdentifier: String,
        displayName: String,
        teamIdentifier: String,
        profileUUID: String,
        expiresAt: Date,
        usesLiveContainer: Bool = false
    ) -> Bool {
        guard CompanionURLRouter.isValidBundleIdentifier(bundleIdentifier) else {
            statusBanner = "Invalid bundle identifier: \(bundleIdentifier)"
            return false
        }
        guard !teamIdentifier.isEmpty else {
            statusBanner = "Team identifier is required."
            return false
        }
        let record = ManagedAppRecord(
            bundleIdentifier: bundleIdentifier,
            displayName: displayName.isEmpty ? bundleIdentifier : displayName,
            teamIdentifier: teamIdentifier,
            profileUUID: profileUUID,
            installedAt: Date(),
            expiresAt: expiresAt,
            usesLiveContainer: usesLiveContainer
        )
        let admission = SlotTracker.canInstall(app: record, existingApps: apps)
        guard admission == .allowed else {
            statusBanner = "Cannot register app: free Personal Team slot limit reached."
            return false
        }
        var current = repository.loadApps()
        if let idx = current.firstIndex(where: { $0.bundleIdentifier == bundleIdentifier }) {
            current[idx] = record
        } else {
            current.append(record)
        }
        repository.saveApps(current)
        apps = current
        statusBanner = "Registered \(record.displayName) (\(record.bundleIdentifier))."
        return true
    }

    public func removeApp(bundleIdentifier: String) {
        var current = repository.loadApps()
        current.removeAll { $0.bundleIdentifier == bundleIdentifier }
        repository.saveApps(current)
        apps = current
        statusBanner = "Removed \(bundleIdentifier)."
    }

    public func handleIncomingURL(_ url: URL) async {
        do {
            let route = try CompanionURLRouter.parse(url)
            switch route {
            case .refreshAll:
                // External URL links never force-refresh without explicit in-app confirmation.
                await refreshAll(force: false)
            case let .refresh(bundleIdentifier):
                // Refresh only the named bundle ID and never force from an external URL.
                await refresh(bundleIdentifier: bundleIdentifier, force: false)
            case .status:
                statusBanner = statusSummaryText(at: Date())
            case let .probeReport(report):
                // Preserve untrusted provenance; never mutate verified local app records.
                lastProbeReport = report
                statusBanner = "External (untrusted) probe report recorded for \(report.bundleIdentifier)"
            }
        } catch {
            statusBanner = "Invalid link: \(error.localizedDescription)"
        }
    }

    /// Runs `LoopbackRefreshCoordinator.refreshAll` and returns `true` only when
    /// no app encountered an error or unverified rollback.
    @discardableResult
    public func refreshAll(force: Bool = false) async -> Bool {
        guard !isRefreshing else {
            statusBanner = "Refresh already in progress."
            return false
        }
        guard configuration.isAnisetteURLValid() else {
            let safe = RefreshConfiguration.redactedURLDescription(configuration.anisetteURL.absoluteString)
            statusBanner = "Configure a valid HTTPS Anisette URL in Settings (current: \(safe))."
            return false
        }
        guard hasPairingFile else {
            statusBanner = "Import a device pairing file before refreshing."
            return false
        }
        guard !apps.isEmpty else {
            statusBanner = "No managed apps registered."
            return false
        }

        isRefreshing = true
        defer { isRefreshing = false }

        let results = await coordinator.refreshAll(force: force)
        apps = repository.loadApps()

        guard !results.isEmpty else {
            statusBanner = "No managed apps registered."
            return false
        }

        let failures = results.filter { $0.errorMessage != nil }
        let refreshed = results.filter { !$0.skipped && $0.errorMessage == nil }

        if let firstFailure = failures.first {
            statusBanner = "Refresh failed for \(firstFailure.bundleIdentifier): \(firstFailure.errorMessage ?? "unknown error")"
            return false
        }
        if refreshed.isEmpty {
            statusBanner = "All apps are valid outside the renewal window."
            return true
        }
        statusBanner = "Refreshed \(refreshed.count) app(s) over loopback."
        return true
    }

    /// Refreshes ONLY the named bundle identifier via `LoopbackRefreshCoordinator`.
    @discardableResult
    public func refresh(bundleIdentifier: String, force: Bool = false) async -> Bool {
        guard CompanionURLRouter.isValidBundleIdentifier(bundleIdentifier) else {
            statusBanner = "Invalid bundle identifier."
            return false
        }
        guard !isRefreshing else {
            statusBanner = "Refresh already in progress."
            return false
        }
        guard apps.contains(where: { $0.bundleIdentifier == bundleIdentifier }) else {
            statusBanner = "Unknown bundle identifier: \(bundleIdentifier)"
            return false
        }
        guard configuration.isAnisetteURLValid() else {
            let safe = RefreshConfiguration.redactedURLDescription(configuration.anisetteURL.absoluteString)
            statusBanner = "Configure a valid HTTPS Anisette URL in Settings (current: \(safe))."
            return false
        }
        guard hasPairingFile else {
            statusBanner = "Import a device pairing file before refreshing."
            return false
        }

        isRefreshing = true
        defer { isRefreshing = false }

        do {
            let result = try await coordinator.refresh(bundleIdentifier: bundleIdentifier, force: force)
            apps = repository.loadApps()
            if let errorMessage = result.errorMessage {
                statusBanner = "Refresh failed for \(bundleIdentifier): \(errorMessage)"
                return false
            }
            if result.skipped {
                statusBanner = "\(bundleIdentifier) is valid outside the renewal window."
            } else {
                statusBanner = "Refreshed \(bundleIdentifier) over loopback."
            }
            return true
        } catch {
            statusBanner = "Refresh failed for \(bundleIdentifier): \(error.localizedDescription)"
            return false
        }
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
