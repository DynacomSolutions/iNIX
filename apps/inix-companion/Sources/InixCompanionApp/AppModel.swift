import Combine
import Foundation
import InixCompanionCore
import InixCompanionLive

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
        static let tunnelAddress = "dev.dynacom.inix.companion.tunnelAddress"
        static let lastProbeReport = "dev.dynacom.inix.companion.lastProbeReport"
    }

    // One process can have several models (UI, intents and scheduled tasks).
    private static let sharedDrivers = LiveCompanion(store: KeychainCredentialStore()) {
        UserDefaults.standard.string(forKey: DefaultsKey.tunnelAddress) ?? ""
    }
    private let drivers: LiveCompanion
    private let defaults: UserDefaults
    private let repository: AppStoreRepository
    private let coordinator: LoopbackRefreshCoordinator
    private let notifier: UserNotificationFailureNotifier
    private let encoder = JSONEncoder()
    private let decoder = JSONDecoder()

    @Published public var configuration: RefreshConfiguration {
        didSet { saveConfiguration() }
    }

    @Published public var tunnelAddress: String {
        didSet { defaults.set(tunnelAddress, forKey: DefaultsKey.tunnelAddress) }
    }
    @Published public private(set) var hasPairingFile: Bool
    @Published public private(set) var signedIn: Bool
    @Published public private(set) var needsCode = false
    @Published public private(set) var configuring = false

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
        let defaultsBox = SendableDefaultsBox(defaults)
        let liveDrivers = defaults === UserDefaults.standard ? Self.sharedDrivers :
            LiveCompanion(store: KeychainCredentialStore()) {
                defaultsBox.string(forKey: DefaultsKey.tunnelAddress) ?? ""
            }
        self.drivers = liveDrivers
        self.configuration = initialConfig
        self.tunnelAddress = defaults.string(forKey: DefaultsKey.tunnelAddress) ?? ""
        self.hasPairingFile = liveDrivers.configured
        self.signedIn = liveDrivers.signedIn
        self.apps = concreteRepo.loadApps()

        if let probeData = defaults.data(forKey: DefaultsKey.lastProbeReport),
           let decodedProbe = try? decoder.decode(ProbeStatusReport.self, from: probeData) {
            self.lastProbeReport = decodedProbe
        } else {
            self.lastProbeReport = nil
        }

        let concreteBridge = bridge ?? liveDrivers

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
            pairingFileAvailable: { liveDrivers.configured }
        )
    }

    public var slotSummary: SlotSummary {
        SlotTracker.summarise(apps: apps)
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

    public func importUSBFile(_ source: URL, passphrase: String?) async {
        configuring = true
        defer { configuring = false }
        let scoped = source.startAccessingSecurityScopedResource()
        defer { if scoped { source.stopAccessingSecurityScopedResource() } }
        do {
            if let passphrase {
                let server = try await drivers.importSetup(from: source, passphrase: passphrase,
                                                           bundleID: Bundle.main.bundleIdentifier ?? "",
                                                           repository: repository)
                configuration.anisetteURL = server
                apps = repository.loadApps()
                hasPairingFile = drivers.configured
                signedIn = drivers.signedIn
                needsCode = false
                statusBanner = "USB setup imported. Sign in to enable refresh."
            } else {
                try await drivers.importPairing(from: source)
                statusBanner = "Device pairing record updated."
            }
        } catch {
            statusBanner = (error as? LocalizedError)?.errorDescription ?? "Could not import the selected file."
        }
    }

    public func authenticate(name: String, password: String, code: String) async {
        configuring = true
        defer { configuring = false }
        do {
            if needsCode {
                try await drivers.submitCode(code)
                needsCode = false
            } else {
                needsCode = try await !drivers.signIn(account: name, password: password,
                                                      server: configuration.anisetteURL)
            }
            signedIn = drivers.signedIn
            statusBanner = needsCode ? "Enter the code from your trusted device." : "Signed in to your Personal Team."
        } catch {
            statusBanner = (error as? LocalizedError)?.errorDescription ?? "Could not authenticate with Apple."
        }
    }

    public func signOut() async {
        await drivers.signOut()
        needsCode = false
        signedIn = drivers.signedIn
        statusBanner = signedIn ? "Unlock your device and try again." : "Signed out."
    }

    public func reloadInstalledProfile() async {
        if let id = Bundle.main.bundleIdentifier,
           let profile = Bundle.main.url(forResource: "embedded", withExtension: "mobileprovision") {
            do {
                try await drivers.reconcileSelf(bundleID: id, embedded: profile, repository: repository)
            } catch {
                statusBanner = "Could not verify the installed companion profile."
            }
        }
        apps = repository.loadApps()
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
        do {
            apps = try repository.register(record)
        } catch RegistrationError.slotLimit {
            statusBanner = "Cannot register app: free Personal Team slot limit reached."
            return false
        } catch {
            statusBanner = "Cannot save the managed app."
            return false
        }
        statusBanner = "Registered \(record.displayName) (\(record.bundleIdentifier))."
        return true
    }

    public func removeApp(bundleIdentifier: String) {
        do {
            apps = try repository.updateApps { current in
                current.removeAll { $0.bundleIdentifier == bundleIdentifier }
                return current
            }
            statusBanner = "Removed \(bundleIdentifier)."
        } catch {
            statusBanner = "Cannot remove the managed app."
        }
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
            statusBanner = "Import your encrypted USB setup in Settings."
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
            statusBanner = "Import your encrypted USB setup in Settings."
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
