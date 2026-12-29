import Foundation
import InixCompanionCore

/// Shared by manual actions, App Intents and BGTaskScheduler. Authenticated
/// metadata and content digests bind each install to one verified renewal.
public actor LiveCompanion: AnisetteClient, DeveloperServicesClient, AppResigner, SignatureVerifier, LoopbackInstaller {
    private let storage: SetupStorage
    private let account: DeveloperAccount
    private let trust: ProfileTrust
    private let signer: BundleSigner
    private let dial: Dial
    private let tunnelAddress: @Sendable () -> String
    private let now: @Sendable () -> Date
    private static let replacementPair = "usb.updated-pairing"

    private struct Receipt {
        let team: String
        let uuid: String
        let expires: Date
        let digest: Data
        let profileDigest: Data
        let previous: ManagedAppRecord
        var checked = false

        func matches(_ artifact: SignedArtifact) throws -> Bool {
            guard team == artifact.teamIdentifier, uuid == artifact.profileUUID, expires == artifact.expirationDate,
                  previous.id == artifact.bundleIdentifier else { return false }
            return try digest.authenticates(artifact.ipaData.sha256())
        }
    }
    private var receipts: [String: Receipt] = [:]
    private var priorInstalls: [String: (path: String, record: ManagedAppRecord)] = [:]

    #if os(iOS)
    public init(store: CredentialStore, tunnelAddress: @escaping @Sendable () -> String) {
        self.init(directory: URL.applicationSupportDirectory.appendingPathComponent("InixCompanion/USB"),
                  store: store, transport: DirectTransport(), trust: .apple, signer: DeviceSigner(),
                  dial: { try TunnelChannel(address: $0, port: $1) }, tunnelAddress: tunnelAddress)
    }
    #endif

    init(directory: URL, store: CredentialStore, transport: Transport, trust: ProfileTrust, signer: BundleSigner,
         dial: @escaping Dial, tunnelAddress: @escaping @Sendable () -> String,
         now: @escaping @Sendable () -> Date = { Date() }) {
        let storage = SetupStorage(directory: directory, store: store)
        self.storage = storage
        self.account = DeveloperAccount(transport: transport, storage: storage, trust: trust, clock: now)
        self.trust = trust
        self.signer = signer
        self.dial = dial
        self.tunnelAddress = tunnelAddress
        self.now = now
    }

    public nonisolated var configured: Bool { storage.configured }
    public nonisolated var signedIn: Bool { account.signedIn }

    public func importSetup(from url: URL, passphrase: String, bundleID: String,
                            repository: AppStoreRepository) async throws -> URL {
        let server = try storage.install(data: Data(contentsOf: url), passphrase: passphrase,
                                         bundleID: bundleID, repository: repository, trust: trust)
        storage.store.delete(account: Self.replacementPair)
        receipts.removeAll()
        priorInstalls.removeAll()
        await account.signOut()
        return server
    }

    public func importPairing(from url: URL) throws {
        guard configured else { throw DriverError.setup }
        let data = try Data(contentsOf: url)
        _ = try PairingRecord(data: data)
        guard storage.store.setData(data, forAccount: Self.replacementPair) else { throw DriverError.keychain }
    }

    public func signIn(account name: String, password: String, server: URL) async throws -> Bool {
        guard configured else { throw DriverError.setup }
        return try await account.signIn(Login(account: name, password: password), url: server)
    }

    public func submitCode(_ code: String) async throws { try await account.verify(code) }
    public func signOut() async {
        receipts.removeAll()
        await account.signOut()
    }

    public func fetchHeaders(from anisetteURL: URL) async throws -> [String: String] {
        try await account.fetchHeaders(from: anisetteURL)
    }

    public func renewProfile(for app: ManagedAppRecord, anisetteHeaders: [String: String],
                             now: Date) async throws -> RenewedProfileResult {
        try await account.renewProfile(for: app, anisetteHeaders: anisetteHeaders, now: now)
    }

    public func resign(app: ManagedAppRecord, profile: RenewedProfileResult) throws -> SignedArtifact {
        receipts[app.id] = nil
        guard signedIn else { throw DriverError.account }
        let setup = try storage.load()
        let product = try setup.product(for: app.id)
        try product.validate(team: setup.team)
        let cert = try account.savedCertificate(setup)
        guard setup.team == app.teamIdentifier, setup.validIdentity(cert, through: profile.expirationDate),
              try trust.validate(profile.mobileprovisionData, setup: setup, product: product,
                                 certificate: cert, now: now()) == profile else { throw DriverError.profile }
        let entitlements = try ProfileTrust.entitlements(team: setup.team, identifier: app.id)
        let signed = try signer.sign(product: product, profile: profile.mobileprovisionData,
                                     entitlements: entitlements, pem: setup.privateKey, certificate: cert)
        // Verify all seals before constructing the archive. Only the executable,
        // Info.plist, provisioning profile, CodeResources, and verified app icons
        // enter the ZIP, in memory, from the verified bytes.
        try MachOSignature(executable: signed.executable)
            .verify(product: product, team: setup.team, resources: signed.resources,
                    profile: profile.mobileprovisionData, certificate: cert)
        let ipa = try signed.archive(product, profile: profile.mobileprovisionData)
        receipts[app.id] = try Receipt(team: setup.team, uuid: profile.profileUUID, expires: profile.expirationDate,
                                       digest: ipa.sha256(), profileDigest: profile.mobileprovisionData.sha256(),
                                       previous: app)
        return SignedArtifact(bundleIdentifier: app.id, teamIdentifier: setup.team, profileUUID: profile.profileUUID,
                              expirationDate: profile.expirationDate, ipaData: ipa)
    }

    public func verify(artifact: SignedArtifact, expectedTeamID: String, expectedBundleID: String) throws {
        guard let receipt = receipts[expectedBundleID], expectedTeamID == receipt.team, receipt.expires > now(),
              try receipt.matches(artifact) else { throw DriverError.signature }
        receipts[expectedBundleID]?.checked = true
    }

    private func connect(_ setup: Setup) throws -> Lockdown {
        let raw = storage.store.data(forAccount: Self.replacementPair) ?? setup.pairing
        return try Lockdown(address: tunnelAddress(), pairing: PairingRecord(data: raw), udid: setup.udid, dial: dial)
    }

    public func installOverLoopback(artifact: SignedArtifact) throws {
        let id = artifact.bundleIdentifier
        priorInstalls[id] = nil
        guard let receipt = receipts.removeValue(forKey: id), receipt.checked, receipt.expires > now(),
              try receipt.matches(artifact) else { throw DriverError.signature }
        let setup = try storage.load()
        let version = try setup.product(for: id).info.plist().string("CFBundleVersion")
        guard receipt.team == setup.team else { throw DriverError.setupMismatch }
        try Task.checkCancellation()
        let connection = try connect(setup)
        defer { connection.stop() }
        priorInstalls[id] = (try connection.installedPath(id), receipt.previous)
        try connection.upgrade(artifact, version: version)
        // Re-signing leaves the build version unchanged. Confirm the exact CMS
        // bytes previously verified against the team, app, device and identity.
        guard try connection.installedProfiles().contains(where: {
            try receipt.profileDigest.authenticates($0.sha256())
        }) else { throw DriverError.install }
        priorInstalls[id] = nil
    }

    public func verifyDeviceState(bundleIdentifier: String, expectedExpiration: Date) -> Bool? {
        guard let prior = priorInstalls.removeValue(forKey: bundleIdentifier),
              expectedExpiration == prior.record.expiresAt else { return nil }
        do {
            let setup = try storage.load()
            let connection = try connect(setup)
            defer { connection.stop() }
            guard try connection.installedPath(bundleIdentifier) == prior.path else { return false }
            // A version number alone cannot distinguish two signatures of the same build.
            let product = try setup.product(for: bundleIdentifier)
            let cert = try account.savedCertificate(setup)
            for data in try connection.installedProfiles() {
                guard let result = try? trust.validate(data, setup: setup, product: product, certificate: cert,
                                                       now: now()) else { continue }
                if result.profileUUID == prior.record.profileUUID, result.expirationDate == expectedExpiration {
                    return true
                }
            }
            return nil
        } catch { return nil }
    }

    /// The OS can terminate the companion during its own upgrade. Reconcile
    /// its actual signed, embedded profile at the next launch.
    public func reconcileSelf(bundleID: String, embedded: URL, repository: AppStoreRepository) throws {
        guard configured else { return }
        let setup = try storage.load()
        let product = try setup.product(for: bundleID)
        guard product.name == Product.companion else { throw DriverError.setupMismatch }
        let result = try trust.validate(Data(contentsOf: embedded), setup: setup, product: product,
                                        certificate: account.savedCertificate(setup), now: now())
        try repository.updateApps { records in
            guard let index = records.firstIndex(where: { $0.id == bundleID && $0.teamIdentifier == setup.team }),
                  result.expirationDate > records[index].expiresAt else { return }
            records[index].expiresAt = result.expirationDate
            records[index].profileUUID = result.profileUUID
            records[index].lastRollbackVerified = nil
            records[index].lastRefreshError = nil
            records[index].lastRefreshAt = result.creationDate
        }
    }
}
