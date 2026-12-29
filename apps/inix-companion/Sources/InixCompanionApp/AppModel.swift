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
        static let language = AppLanguage.defaultsKey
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
    @Published public var language: AppLanguage {
        didSet {
            defaults.set(language.rawValue, forKey: DefaultsKey.language)
            if statusBanner == CompanionLocalizer.text("banner.idle", language: oldValue) {
                statusBanner = tr("banner.idle")
            }
        }
    }
    @Published public var statusBanner: String = CompanionLocalizer.text("banner.idle", language: .enGB)

    public func tr(_ key: String) -> String {
        CompanionLocalizer.text(key, language: language)
    }

    public func trf(_ key: String, _ arguments: CVarArg...) -> String {
        let template = CompanionLocalizer.text(key, language: language)
        return String(format: template, locale: language.locale, arguments: arguments)
    }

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
        let storedLanguage = defaults.string(forKey: DefaultsKey.language)
        let resolvedLanguage = AppLanguage.resolve(storedValue: storedLanguage)
        self.language = resolvedLanguage
        self.statusBanner = CompanionLocalizer.text("banner.idle", language: resolvedLanguage)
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
            pairingFileAvailable: { liveDrivers.configured },
            languageProvider: {
                AppLanguage.resolve(storedValue: defaultsBox.string(forKey: DefaultsKey.language))
            }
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
            statusBanner = trf("banner.anisette_rejected", safe)
            return false
        }
        configuration.anisetteURL = url
        statusBanner = trf("banner.anisette_saved", RefreshConfiguration.redactedURLDescription(url.absoluteString))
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
                statusBanner = tr("banner.usb_imported")
            } else {
                try await drivers.importPairing(from: source)
                statusBanner = tr("banner.pairing_updated")
            }
        } catch {
            statusBanner = (error as? LocalizedError)?.errorDescription ?? tr("banner.import_failed")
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
            statusBanner = needsCode ? tr("banner.auth_code_prompt") : tr("banner.auth_signed_in")
        } catch {
            statusBanner = (error as? LocalizedError)?.errorDescription ?? tr("banner.auth_failed")
        }
    }

    public func signOut() async {
        await drivers.signOut()
        needsCode = false
        signedIn = drivers.signedIn
        statusBanner = signedIn ? tr("banner.sign_out_locked") : tr("banner.signed_out")
    }

    public func reloadInstalledProfile() async {
        if let id = Bundle.main.bundleIdentifier,
           let profile = Bundle.main.url(forResource: "embedded", withExtension: "mobileprovision") {
            do {
                try await drivers.reconcileSelf(bundleID: id, embedded: profile, repository: repository)
            } catch {
                statusBanner = tr("banner.profile_verify_failed")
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
            statusBanner = trf("banner.invalid_bundle_id", bundleIdentifier)
            return false
        }
        guard !teamIdentifier.isEmpty else {
            statusBanner = tr("banner.team_id_required")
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
            statusBanner = tr("banner.slot_limit")
            return false
        } catch {
            statusBanner = tr("banner.save_app_failed")
            return false
        }
        statusBanner = trf("banner.registered_app", record.displayName, record.bundleIdentifier)
        return true
    }

    public func removeApp(bundleIdentifier: String) {
        do {
            apps = try repository.updateApps { current in
                current.removeAll { $0.bundleIdentifier == bundleIdentifier }
                return current
            }
            statusBanner = trf("banner.removed_app", bundleIdentifier)
        } catch {
            statusBanner = tr("banner.remove_app_failed")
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
                statusBanner = trf("banner.probe_recorded", report.bundleIdentifier)
            }
        } catch {
            statusBanner = trf("banner.invalid_link", error.localizedDescription)
        }
    }

    /// Runs `LoopbackRefreshCoordinator.refreshAll` and returns `true` only when
    /// no app encountered an error or unverified rollback.
    @discardableResult
    public func refreshAll(force: Bool = false) async -> Bool {
        guard !isRefreshing else {
            statusBanner = tr("banner.refresh_in_progress")
            return false
        }
        guard configuration.isAnisetteURLValid() else {
            let safe = RefreshConfiguration.redactedURLDescription(configuration.anisetteURL.absoluteString)
            statusBanner = trf("banner.configure_anisette", safe)
            return false
        }
        guard hasPairingFile else {
            statusBanner = tr("banner.import_usb_first")
            return false
        }
        guard !apps.isEmpty else {
            statusBanner = tr("banner.no_managed_apps")
            return false
        }

        isRefreshing = true
        defer { isRefreshing = false }

        let results = await coordinator.refreshAll(force: force)
        apps = repository.loadApps()

        guard !results.isEmpty else {
            statusBanner = tr("banner.no_managed_apps")
            return false
        }

        let failures = results.filter { $0.errorMessage != nil }
        let refreshed = results.filter { !$0.skipped && $0.errorMessage == nil }

        if let firstFailure = failures.first {
            statusBanner = trf(
                "banner.refresh_failed",
                firstFailure.bundleIdentifier,
                firstFailure.errorMessage ?? tr("banner.unknown_error")
            )
            return false
        }
        if refreshed.isEmpty {
            statusBanner = tr("banner.all_apps_valid")
            return true
        }
        statusBanner = trf("banner.refreshed_count", refreshed.count)
        return true
    }

    /// Refreshes ONLY the named bundle identifier via `LoopbackRefreshCoordinator`.
    @discardableResult
    public func refresh(bundleIdentifier: String, force: Bool = false) async -> Bool {
        guard CompanionURLRouter.isValidBundleIdentifier(bundleIdentifier) else {
            statusBanner = tr("banner.invalid_bundle_id_short")
            return false
        }
        guard !isRefreshing else {
            statusBanner = tr("banner.refresh_in_progress")
            return false
        }
        guard apps.contains(where: { $0.bundleIdentifier == bundleIdentifier }) else {
            statusBanner = trf("banner.unknown_bundle_id", bundleIdentifier)
            return false
        }
        guard configuration.isAnisetteURLValid() else {
            let safe = RefreshConfiguration.redactedURLDescription(configuration.anisetteURL.absoluteString)
            statusBanner = trf("banner.configure_anisette", safe)
            return false
        }
        guard hasPairingFile else {
            statusBanner = tr("banner.import_usb_first")
            return false
        }

        isRefreshing = true
        defer { isRefreshing = false }

        do {
            let result = try await coordinator.refresh(bundleIdentifier: bundleIdentifier, force: force)
            apps = repository.loadApps()
            if let errorMessage = result.errorMessage {
                statusBanner = trf("banner.refresh_failed", bundleIdentifier, errorMessage)
                return false
            }
            if result.skipped {
                statusBanner = trf("banner.bundle_valid", bundleIdentifier)
            } else {
                statusBanner = trf("banner.refreshed_bundle", bundleIdentifier)
            }
            return true
        } catch {
            statusBanner = trf("banner.refresh_failed", bundleIdentifier, error.localizedDescription)
            return false
        }
    }

    public func statusSummaryText(at now: Date) -> String {
        let summary = slotSummary
        return trf(
            "banner.status_summary",
            summary.activeAppsUsed,
            summary.activeAppsLimit,
            summary.appIDsUsed,
            summary.appIDsLimit,
            Int(configuration.refreshBeforeExpiry)
        )
    }

    public func applyLayerATestThreshold() {
        configuration.refreshBeforeExpiry = RefreshPolicyConstants.layerATestRefreshBeforeExpiry
        statusBanner = tr("banner.threshold_layer_a")
    }

    public func applyDefaultThreshold() {
        configuration.refreshBeforeExpiry = RefreshPolicyConstants.defaultRefreshBeforeExpiry
        statusBanner = tr("banner.threshold_default")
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
