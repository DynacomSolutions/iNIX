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
}

public protocol AppStoreRepository: AnyObject {
    func loadApps() -> [ManagedAppRecord]
    func saveApps(_ apps: [ManagedAppRecord])
}

public protocol FailureNotifier: Sendable {
    func notify(decision: NotificationDecision) async
}

public enum CoordinatorError: Error, Equatable, Sendable {
    case appNotFound(String)
    case invalidAnisetteURL(String)
    case missingPairingFile
    case nonMonotonicExpiration(previous: Date, renewed: Date)
    case signatureVerificationFailed(String)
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

public final class LoopbackRefreshCoordinator {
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
        clock: @escaping () -> Date = { Date() }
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
    }

    public func refreshAll(force: Bool = false) async -> [RefreshAttemptResult] {
        let apps = repository.loadApps()
        var results: [RefreshAttemptResult] = []
        results.reserveCapacity(apps.count)
        for app in apps {
            let result = await refresh(app: app, force: force)
            results.append(result)
        }
        return results
    }

    public func refresh(bundleIdentifier: String, force: Bool = false) async throws -> RefreshAttemptResult {
        guard let app = repository.loadApps().first(where: { $0.bundleIdentifier == bundleIdentifier }) else {
            throw CoordinatorError.appNotFound(bundleIdentifier)
        }
        return await refresh(app: app, force: force)
    }

    private func refresh(app: ManagedAppRecord, force: Bool) async -> RefreshAttemptResult {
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

        do {
            guard config.isAnisetteURLValid() else {
                throw CoordinatorError.invalidAnisetteURL(config.anisetteURL.absoluteString)
            }
            guard pairingFileAvailable() else {
                throw CoordinatorError.missingPairingFile
            }

            machine.beginAnisetteFetch()
            let headers = try await anisetteClient.fetchHeaders(from: config.anisetteURL)

            machine.beginProfileRenewal()
            let renewed = try await developerServices.renewProfile(
                for: app,
                anisetteHeaders: headers,
                now: now
            )

            guard renewed.expirationDate > app.expiresAt else {
                throw CoordinatorError.nonMonotonicExpiration(
                    previous: app.expiresAt,
                    renewed: renewed.expirationDate
                )
            }

            machine.beginResign()
            let signed = try await resigner.resign(app: app, profile: renewed)

            machine.beginSignatureVerification()
            try await verifier.verify(
                artifact: signed,
                expectedTeamID: renewed.teamIdentifier,
                expectedBundleID: app.bundleIdentifier
            )
            machine.markSignatureVerified()

            guard machine.beginInstall() else {
                throw CoordinatorError.signatureVerificationFailed("Atomic install guard rejected unverified artifact")
            }

            try await installer.installOverLoopback(artifact: signed)
            machine.markSucceeded(newExpiration: renewed.expirationDate)

            updateStoredRecord(bundleIdentifier: app.bundleIdentifier) { record in
                record.profileUUID = renewed.profileUUID
                record.teamIdentifier = renewed.teamIdentifier
                record.expiresAt = renewed.expirationDate
                record.lastRefreshAt = now
                record.lastRefreshError = nil
            }

            return RefreshAttemptResult(
                bundleIdentifier: app.bundleIdentifier,
                state: machine.state,
                previousExpiration: app.expiresAt,
                resultingExpiration: renewed.expirationDate,
                profileUUID: renewed.profileUUID,
                skipped: false,
                rolledBack: false
            )
        } catch {
            let reason = describe(error)
            machine.rollback(reason: reason)

            updateStoredRecord(bundleIdentifier: app.bundleIdentifier) { record in
                record.lastRefreshError = reason
            }

            let alert = RefreshPolicy.notificationForRefreshFailure(
                appName: app.displayName,
                bundleIdentifier: app.bundleIdentifier,
                expiresAt: app.expiresAt,
                now: now,
                errorMessage: reason,
                alertBeforeExpiry: config.failureAlertThreshold
            )
            await notifier.notify(decision: alert)

            return RefreshAttemptResult(
                bundleIdentifier: app.bundleIdentifier,
                state: machine.state,
                previousExpiration: app.expiresAt,
                resultingExpiration: app.expiresAt,
                profileUUID: app.profileUUID,
                skipped: false,
                rolledBack: true,
                errorMessage: reason
            )
        }
    }

    private func updateStoredRecord(
        bundleIdentifier: String,
        mutate: (inout ManagedAppRecord) -> Void
    ) {
        var apps = repository.loadApps()
        guard let index = apps.firstIndex(where: { $0.bundleIdentifier == bundleIdentifier }) else {
            return
        }
        mutate(&apps[index])
        repository.saveApps(apps)
    }

    private func describe(_ error: Error) -> String {
        switch error {
        case let CoordinatorError.invalidAnisetteURL(url):
            return "Invalid Anisette URL: \(url)"
        case CoordinatorError.missingPairingFile:
            return "Stored device pairing file is missing"
        case let CoordinatorError.nonMonotonicExpiration(previous, renewed):
            return "Renewed profile expiration (\(renewed)) is not newer than \(previous)"
        case let CoordinatorError.signatureVerificationFailed(detail):
            return "Signature verification failed: \(detail)"
        default:
            return error.localizedDescription
        }
    }
}
