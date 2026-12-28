import Foundation

public struct RenewedProfileResult: Equatable, Sendable {
    public let profileUUID: String
    public let teamIdentifier: String
    public let creationDate: Date
    public let expirationDate: Date
    public let mobileprovisionData: Data

    public init(
        profileUUID: String,
        teamIdentifier: String,
        creationDate: Date,
        expirationDate: Date,
        mobileprovisionData: Data
    ) {
        self.profileUUID = profileUUID
        self.teamIdentifier = teamIdentifier
        self.creationDate = creationDate
        self.expirationDate = expirationDate
        self.mobileprovisionData = mobileprovisionData
    }
}

public struct SignedArtifact: Equatable, Sendable {
    public let bundleIdentifier: String
    public let teamIdentifier: String
    public let profileUUID: String
    public let expirationDate: Date
    public let ipaData: Data

    public init(
        bundleIdentifier: String,
        teamIdentifier: String,
        profileUUID: String,
        expirationDate: Date,
        ipaData: Data
    ) {
        self.bundleIdentifier = bundleIdentifier
        self.teamIdentifier = teamIdentifier
        self.profileUUID = profileUUID
        self.expirationDate = expirationDate
        self.ipaData = ipaData
    }
}

public protocol AnisetteClient: Sendable {
    func fetchHeaders(from anisetteURL: URL) async throws -> [String: String]
}

public protocol DeveloperServicesClient: Sendable {
    func renewProfile(
        for app: ManagedAppRecord,
        anisetteHeaders: [String: String],
        now: Date
    ) async throws -> RenewedProfileResult
}

public protocol AppResigner: Sendable {
    func resign(app: ManagedAppRecord, profile: RenewedProfileResult) async throws -> SignedArtifact
}

public protocol SignatureVerifier: Sendable {
    func verify(artifact: SignedArtifact, expectedTeamID: String, expectedBundleID: String) async throws
}

public protocol LoopbackInstaller: Sendable {
    func installOverLoopback(artifact: SignedArtifact) async throws

    /// Optional post-failure device check. Return `true` if the previous app
    /// version/expiration is confirmed intact, `false` if altered, or `nil`
    /// if device state could not be verified.
    func verifyDeviceState(bundleIdentifier: String, expectedExpiration: Date) async -> Bool?
}

public extension LoopbackInstaller {
    func verifyDeviceState(bundleIdentifier: String, expectedExpiration: Date) async -> Bool? {
        nil
    }
}

public protocol FailureNotifier: Sendable {
    func notify(decision: NotificationDecision) async
    func notify(decision: NotificationDecision, bundleIdentifier: String) async
    func cancelNotifications(for bundleIdentifier: String) async
}

public extension FailureNotifier {
    func notify(decision: NotificationDecision, bundleIdentifier: String) async {
        await notify(decision: decision)
    }

    func cancelNotifications(for bundleIdentifier: String) async {}
}

public enum CoordinatorError: Error, Equatable, Sendable {
    case appNotFound(String)
    case invalidAnisetteURL(String)
    case missingPairingFile
    case teamIdentifierMismatch(expected: String, actual: String)
    case artifactMetadataMismatch(String)
    case nonMonotonicExpiration(previous: Date, renewed: Date)
    case signatureVerificationFailed(String)
    case refreshAlreadyInProgress(String)
    case cancelled
}

public struct RefreshAttemptResult: Equatable, Sendable {
    public let bundleIdentifier: String
    public let state: RefreshState
    public let previousExpiration: Date
    public let resultingExpiration: Date
    public let profileUUID: String
    public let skipped: Bool
    public let rolledBack: Bool
    public let errorMessage: String?

    public init(
        bundleIdentifier: String,
        state: RefreshState,
        previousExpiration: Date,
        resultingExpiration: Date,
        profileUUID: String,
        skipped: Bool,
        rolledBack: Bool,
        errorMessage: String? = nil
    ) {
        self.bundleIdentifier = bundleIdentifier
        self.state = state
        self.previousExpiration = previousExpiration
        self.resultingExpiration = resultingExpiration
        self.profileUUID = profileUUID
        self.skipped = skipped
        self.rolledBack = rolledBack
        self.errorMessage = errorMessage
    }
}

/// Process-wide actor registry preventing overlapping refreshes for the same bundle identifier
/// across distinct coordinator instances (UI, BackgroundRefreshManager, AppIntents).
public actor RefreshFlightRegistry {
    public static let shared = RefreshFlightRegistry()
    private var activeBundles: Set<String> = []

    public init() {}

    public func tryBegin(bundleIdentifier: String) -> Bool {
        if activeBundles.contains(bundleIdentifier) {
            return false
        }
        activeBundles.insert(bundleIdentifier)
        return true
    }

    public func finish(bundleIdentifier: String) {
        activeBundles.remove(bundleIdentifier)
    }
}

public final class LoopbackRefreshCoordinator: @unchecked Sendable {
    private let anisetteClient: AnisetteClient
    private let developerServices: DeveloperServicesClient
    private let resigner: AppResigner
    private let verifier: SignatureVerifier
    private let installer: LoopbackInstaller
    private let repository: AppStoreRepository
    private let notifier: FailureNotifier
    private let configurationProvider: () -> RefreshConfiguration
    private let pairingFileAvailable: () -> Bool
    private let clock: () -> Date
    private let flightRegistry: RefreshFlightRegistry

    public init(
        anisetteClient: AnisetteClient,
        developerServices: DeveloperServicesClient,
        resigner: AppResigner,
        verifier: SignatureVerifier,
        installer: LoopbackInstaller,
        repository: AppStoreRepository,
        notifier: FailureNotifier,
        configurationProvider: @escaping () -> RefreshConfiguration = { .defaultConfiguration },
        pairingFileAvailable: @escaping () -> Bool = { true },
        clock: @escaping () -> Date = { Date() },
        flightRegistry: RefreshFlightRegistry = .shared
    ) {
        self.anisetteClient = anisetteClient
        self.developerServices = developerServices
        self.resigner = resigner
        self.verifier = verifier
        self.installer = installer
        self.repository = repository
        self.notifier = notifier
        self.configurationProvider = configurationProvider
        self.pairingFileAvailable = pairingFileAvailable
        self.clock = clock
        self.flightRegistry = flightRegistry
    }

    public func refreshAll(force: Bool = false) async -> [RefreshAttemptResult] {
        // iOS can terminate the running companion during a self-update.
        let apps = repository.loadApps().sorted { !$0.isCompanion && $1.isCompanion }
        var results: [RefreshAttemptResult] = []
        results.reserveCapacity(apps.count)
        for app in apps {
            let result = await refresh(bundleIdentifier: app.bundleIdentifier, snapshot: app, force: force)
            results.append(result)
        }
        return results
    }

    public func refresh(bundleIdentifier: String, force: Bool = false) async throws -> RefreshAttemptResult {
        guard let initial = repository.loadApps().first(where: { $0.bundleIdentifier == bundleIdentifier }) else {
            throw CoordinatorError.appNotFound(bundleIdentifier)
        }
        return await refresh(bundleIdentifier: bundleIdentifier, snapshot: initial, force: force)
    }

    private func refresh(
        bundleIdentifier: String,
        snapshot: ManagedAppRecord,
        force: Bool
    ) async -> RefreshAttemptResult {
        let acquired = await flightRegistry.tryBegin(bundleIdentifier: bundleIdentifier)
        guard acquired else {
            let message = describe(CoordinatorError.refreshAlreadyInProgress(bundleIdentifier))
            return RefreshAttemptResult(
                bundleIdentifier: bundleIdentifier,
                state: .idle,
                previousExpiration: snapshot.expiresAt,
                resultingExpiration: snapshot.expiresAt,
                profileUUID: snapshot.profileUUID,
                skipped: true,
                rolledBack: false,
                errorMessage: message
            )
        }

        let result = await performLockedRefresh(bundleIdentifier: bundleIdentifier, snapshot: snapshot, force: force)
        // Release synchronously on the await path before returning (never in a detached Task).
        await flightRegistry.finish(bundleIdentifier: bundleIdentifier)
        return result
    }

    private func performLockedRefresh(
        bundleIdentifier: String,
        snapshot: ManagedAppRecord,
        force: Bool
    ) async -> RefreshAttemptResult {
        // Reload the authoritative app record AFTER acquiring the in-flight slot.
        guard let app = repository.loadApps().first(where: { $0.bundleIdentifier == bundleIdentifier }) else {
            // The snapshot identifies the skipped request only. It cannot authorise a renewal.
            return RefreshAttemptResult(
                bundleIdentifier: bundleIdentifier, state: .idle,
                previousExpiration: snapshot.expiresAt, resultingExpiration: snapshot.expiresAt,
                profileUUID: snapshot.profileUUID, skipped: true, rolledBack: false
            )
        }
        let now = clock()
        let config = configurationProvider()
        let decision = RefreshPolicy.evaluate(
            expiresAt: app.expiresAt,
            now: now,
            refreshBeforeExpiry: config.refreshBeforeExpiry
        )

        if !force, case .skip = decision {
            return RefreshAttemptResult(
                bundleIdentifier: app.bundleIdentifier,
                state: .idle,
                previousExpiration: app.expiresAt,
                resultingExpiration: app.expiresAt,
                profileUUID: app.profileUUID,
                skipped: true,
                rolledBack: false
            )
        }

        var machine = RefreshStateMachine(preservedExpiration: app.expiresAt)
        var installStarted = false

        do {
            try Task.checkCancellation()

            guard config.isAnisetteURLValid() else {
                throw CoordinatorError.invalidAnisetteURL(
                    RefreshConfiguration.redactedURLDescription(config.anisetteURL.absoluteString)
                )
            }
            guard pairingFileAvailable() else {
                throw CoordinatorError.missingPairingFile
            }

            machine.beginAnisetteFetch()
            let headers = try await anisetteClient.fetchHeaders(from: config.anisetteURL)

            try Task.checkCancellation()
            machine.beginProfileRenewal()
            let renewed = try await developerServices.renewProfile(
                for: app,
                anisetteHeaders: headers,
                now: now
            )

            // Always bind trust to the stored app.teamIdentifier, never the renewed profile.
            guard renewed.teamIdentifier == app.teamIdentifier else {
                throw CoordinatorError.teamIdentifierMismatch(
                    expected: app.teamIdentifier,
                    actual: renewed.teamIdentifier
                )
            }

            guard renewed.expirationDate > app.expiresAt else {
                throw CoordinatorError.nonMonotonicExpiration(
                    previous: app.expiresAt,
                    renewed: renewed.expirationDate
                )
            }

            try Task.checkCancellation()
            machine.beginResign()
            let signed = try await resigner.resign(app: app, profile: renewed)

            // Verify signed artifact metadata matches stored app & renewed profile before install.
            guard signed.bundleIdentifier == app.bundleIdentifier else {
                throw CoordinatorError.artifactMetadataMismatch(
                    "bundle ID mismatch (expected \(app.bundleIdentifier), got \(signed.bundleIdentifier))"
                )
            }
            guard signed.teamIdentifier == app.teamIdentifier else {
                throw CoordinatorError.artifactMetadataMismatch(
                    "team ID mismatch (expected \(app.teamIdentifier), got \(signed.teamIdentifier))"
                )
            }
            guard signed.profileUUID == renewed.profileUUID else {
                throw CoordinatorError.artifactMetadataMismatch(
                    "profile UUID mismatch (expected \(renewed.profileUUID), got \(signed.profileUUID))"
                )
            }
            guard signed.expirationDate == renewed.expirationDate else {
                throw CoordinatorError.artifactMetadataMismatch(
                    "expiration mismatch (expected \(renewed.expirationDate), got \(signed.expirationDate))"
                )
            }

            machine.beginSignatureVerification()
            try await verifier.verify(
                artifact: signed,
                expectedTeamID: app.teamIdentifier,
                expectedBundleID: app.bundleIdentifier
            )
            machine.markSignatureVerified()

            guard !Task.isCancelled else {
                throw CoordinatorError.cancelled
            }

            guard machine.beginInstall() else {
                throw CoordinatorError.signatureVerificationFailed("Atomic install guard rejected unverified artifact")
            }

            installStarted = true
            try await installer.installOverLoopback(artifact: signed)
            machine.markSucceeded(newExpiration: renewed.expirationDate)

            let saved = updateStoredRecord(app) { record in
                record.profileUUID = renewed.profileUUID
                record.expiresAt = renewed.expirationDate
                record.lastRefreshAt = now
                record.lastRefreshError = nil
                record.lastRollbackVerified = nil
            }

            await notifier.cancelNotifications(for: app.bundleIdentifier)

            return RefreshAttemptResult(
                bundleIdentifier: app.bundleIdentifier,
                state: machine.state,
                previousExpiration: app.expiresAt,
                resultingExpiration: renewed.expirationDate,
                profileUUID: renewed.profileUUID,
                skipped: false,
                rolledBack: false,
                errorMessage: saved ? nil : "Installed the app but could not update its local record."
            )
        } catch {
            let mappedError: Error = (error is CancellationError) ? CoordinatorError.cancelled : error
            let reason = describe(mappedError)

            var verifiedRollback: Bool
            if installStarted {
                let deviceIntact = await installer.verifyDeviceState(
                    bundleIdentifier: app.bundleIdentifier,
                    expectedExpiration: app.expiresAt
                )
                verifiedRollback = (deviceIntact == true)
            } else {
                // A pre-install failure gives no new evidence about an earlier install.
                verifiedRollback = app.lastRollbackVerified != false
            }

            updateStoredRecord(app) { record in
                if !installStarted && record.lastRollbackVerified == false {
                    verifiedRollback = false
                }
                record.lastRefreshError = reason
                record.lastRollbackVerified = verifiedRollback
            }

            if verifiedRollback {
                machine.rollback(reason: reason)
            } else {
                machine.markUnverifiedRollback(reason: reason)
            }

            let alert = RefreshPolicy.notificationForRefreshFailure(
                appName: app.displayName,
                bundleIdentifier: app.bundleIdentifier,
                expiresAt: app.expiresAt,
                now: now,
                errorMessage: reason,
                alertBeforeExpiry: config.failureAlertThreshold
            )
            await notifier.notify(decision: alert, bundleIdentifier: app.bundleIdentifier)

            return RefreshAttemptResult(
                bundleIdentifier: app.bundleIdentifier,
                state: machine.state,
                previousExpiration: app.expiresAt,
                resultingExpiration: app.expiresAt,
                profileUUID: app.profileUUID,
                skipped: false,
                rolledBack: verifiedRollback,
                errorMessage: reason
            )
        }
    }

    @discardableResult
    private func updateStoredRecord(
        _ original: ManagedAppRecord,
        mutate: (inout ManagedAppRecord) -> Void
    ) -> Bool {
        do {
            return try repository.updateApps { apps in
                guard let index = apps.firstIndex(where: {
                    $0.bundleIdentifier == original.bundleIdentifier &&
                    $0.teamIdentifier == original.teamIdentifier &&
                    $0.profileUUID == original.profileUUID &&
                    $0.installedAt == original.installedAt
                }) else { return false }
                mutate(&apps[index])
                return true
            }
        } catch {
            return false
        }
    }

    private func describe(_ error: Error) -> String {
        switch error {
        case let CoordinatorError.invalidAnisetteURL(url):
            return "Invalid Anisette URL: \(RefreshConfiguration.redactedURLDescription(url))"
        case CoordinatorError.missingPairingFile:
            return "Stored device pairing file is missing"
        case let CoordinatorError.teamIdentifierMismatch(expected, actual):
            return "Team identifier mismatch (expected \(expected), got \(actual))"
        case let CoordinatorError.artifactMetadataMismatch(detail):
            return "Signed artifact metadata mismatch: \(detail)"
        case let CoordinatorError.nonMonotonicExpiration(previous, renewed):
            return "Renewed profile expiration (\(renewed)) is not newer than \(previous)"
        case let CoordinatorError.signatureVerificationFailed(detail):
            return "Signature verification failed: \(detail)"
        case let CoordinatorError.refreshAlreadyInProgress(bundleID):
            return "Refresh already in progress for \(bundleID)"
        case CoordinatorError.cancelled:
            return "Refresh cancelled before install"
        default:
            return error.localizedDescription
        }
    }
}
