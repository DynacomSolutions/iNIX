import Foundation
import InixCompanionCore
#if canImport(Security)
import Security
#endif
#if canImport(UserNotifications)
import UserNotifications
#endif

public enum LoopbackBridgeError: Error, LocalizedError, Equatable, Sendable {
    case notConfigured(String)
    case tunnelUnavailable(String)
    case invalidEndpoint(String)
    case invalidResponse(Int)

    public var errorDescription: String? {
        switch self {
        case let .notConfigured(detail):
            return "Loopback refresh not configured: \(detail)"
        case let .tunnelUnavailable(detail):
            return "Loopback tunnel unavailable: \(detail)"
        case let .invalidEndpoint(detail):
            return "Invalid endpoint: \(detail)"
        case let .invalidResponse(statusCode):
            return "Unexpected Anisette HTTP status: \(statusCode)"
        }
    }
}

/// Concrete file-backed repository persisting `ManagedAppRecord` entries as JSON.
public final class FileBackedAppStoreRepository: AppStoreRepository {
    private let fileURL: URL
    private let lock = NSLock()
    private let encoder: JSONEncoder
    private let decoder: JSONDecoder

    public init(fileURL: URL? = nil) {
        if let fileURL {
            self.fileURL = fileURL
        } else {
            let base = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask).first
                ?? FileManager.default.temporaryDirectory
            self.fileURL = base
                .appendingPathComponent("InixCompanion", isDirectory: true)
                .appendingPathComponent("managed-apps.json")
        }
        let enc = JSONEncoder()
        enc.dateEncodingStrategy = .iso8601
        enc.outputFormatting = [.sortedKeys]
        self.encoder = enc

        let dec = JSONDecoder()
        dec.dateDecodingStrategy = .iso8601
        self.decoder = dec
    }

    public func loadApps() -> [ManagedAppRecord] {
        lock.lock()
        defer { lock.unlock() }
        guard let data = try? Data(contentsOf: fileURL),
              let decoded = try? decoder.decode([ManagedAppRecord].self, from: data) else {
            return []
        }
        return decoded
    }

    public func saveApps(_ apps: [ManagedAppRecord]) {
        lock.lock()
        defer { lock.unlock() }
        let directory = fileURL.deletingLastPathComponent()
        try? FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        guard let data = try? encoder.encode(apps) else {
            return
        }
        #if os(iOS)
        try? data.write(to: fileURL, options: [.atomic, .completeFileProtectionUntilFirstUserAuthentication])
        #else
        try? data.write(to: fileURL, options: [.atomic])
        #endif
    }
}

/// Minimal Keychain-backed credential adapter for pairing/account secrets on Apple platforms.
public final class KeychainCredentialStore: Sendable {
    public let service: String

    public init(service: String = "dev.dynacom.inix.companion") {
        self.service = service
    }

    public func setData(_ data: Data, forAccount account: String) -> Bool {
        #if canImport(Security)
        let query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: service,
            kSecAttrAccount as String: account,
        ]
        SecItemDelete(query as CFDictionary)
        var attributes = query
        attributes[kSecValueData as String] = data
        attributes[kSecAttrAccessible as String] = kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly
        return SecItemAdd(attributes as CFDictionary, nil) == errSecSuccess
        #else
        return false
        #endif
    }

    public func data(forAccount account: String) -> Data? {
        #if canImport(Security)
        let query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: service,
            kSecAttrAccount as String: account,
            kSecReturnData as String: true,
            kSecMatchLimit as String: kSecMatchLimitOne,
        ]
        var result: AnyObject?
        let status = SecItemCopyMatching(query as CFDictionary, &result)
        guard status == errSecSuccess else { return nil }
        return result as? Data
        #else
        return nil
        #endif
    }

    public func delete(account: String) {
        #if canImport(Security)
        let query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: service,
            kSecAttrAccount as String: account,
        ]
        SecItemDelete(query as CFDictionary)
        #endif
    }
}

/// Concrete `LoopbackRefreshCoordinator` transport bridge.
///
/// Calls the configured self-hosted Anisette endpoint via `URLSession` and
/// fails closed with explicit `.notConfigured` / `.tunnelUnavailable` errors
/// when no local loopback tunnel or Developer Services driver is bound.
/// Never fabricates successful renewals or installs.
public final class LoopbackRefreshBridge: AnisetteClient, DeveloperServicesClient, AppResigner, SignatureVerifier, LoopbackInstaller, Sendable {
    private let session: URLSession
    private let credentialStore: KeychainCredentialStore
    private let pairingFileURLProvider: @Sendable () -> URL?

    public init(
        session: URLSession = .shared,
        credentialStore: KeychainCredentialStore = KeychainCredentialStore(),
        pairingFileURLProvider: @escaping @Sendable () -> URL? = { nil }
    ) {
        self.session = session
        self.credentialStore = credentialStore
        self.pairingFileURLProvider = pairingFileURLProvider
    }

    public func fetchHeaders(from anisetteURL: URL) async throws -> [String: String] {
        guard RefreshConfiguration.validateAnisetteURL(anisetteURL) else {
            throw LoopbackBridgeError.invalidEndpoint(
                RefreshConfiguration.redactedURLDescription(anisetteURL.absoluteString)
            )
        }
        var request = URLRequest(url: anisetteURL)
        request.httpMethod = "GET"
        request.timeoutInterval = 15

        let (data, response): (Data, URLResponse)
        do {
            (data, response) = try await session.data(for: request)
        } catch {
            throw LoopbackBridgeError.tunnelUnavailable(
                "Anisette endpoint unreachable: \(error.localizedDescription)"
            )
        }

        guard let http = response as? HTTPURLResponse else {
            throw LoopbackBridgeError.invalidResponse(-1)
        }
        guard (200...299).contains(http.statusCode) else {
            throw LoopbackBridgeError.invalidResponse(http.statusCode)
        }
        guard let decoded = try? JSONSerialization.jsonObject(with: data) as? [String: String],
              !decoded.isEmpty else {
            throw LoopbackBridgeError.invalidResponse(http.statusCode)
        }
        return decoded
    }

    public func renewProfile(
        for app: ManagedAppRecord,
        anisetteHeaders: [String: String],
        now: Date
    ) async throws -> RenewedProfileResult {
        guard credentialStore.data(forAccount: "apple-session") != nil else {
            throw LoopbackBridgeError.notConfigured(
                "No Apple session credentials stored in Keychain."
            )
        }
        throw LoopbackBridgeError.notConfigured(
            "Developer Services renewal driver is not attached in this build."
        )
    }

    public func resign(app: ManagedAppRecord, profile: RenewedProfileResult) async throws -> SignedArtifact {
        throw LoopbackBridgeError.notConfigured(
            "On-device resigner driver is not attached in this build."
        )
    }

    public func verify(artifact: SignedArtifact, expectedTeamID: String, expectedBundleID: String) async throws {
        guard artifact.bundleIdentifier == expectedBundleID,
              artifact.teamIdentifier == expectedTeamID else {
            throw CoordinatorError.signatureVerificationFailed(
                "Artifact identity mismatch before cryptographic verification"
            )
        }
        throw LoopbackBridgeError.notConfigured(
            "Cryptographic signature verifier driver is not attached in this build."
        )
    }

    public func installOverLoopback(artifact: SignedArtifact) async throws {
        guard let pairingURL = pairingFileURLProvider(),
              FileManager.default.fileExists(atPath: pairingURL.path) else {
            throw LoopbackBridgeError.tunnelUnavailable(
                "No valid device pairing file configured for loopback install."
            )
        }
        throw LoopbackBridgeError.tunnelUnavailable(
            "Local loopback tunnel driver is not attached in this build."
        )
    }
}

/// Concrete notification dispatcher backed by `UNUserNotificationCenter`.
public final class UserNotificationFailureNotifier: FailureNotifier, Sendable {
    public init() {}

    public func requestAuthorizationIfNeeded() async {
        #if canImport(UserNotifications)
        let center = UNUserNotificationCenter.current()
        _ = try? await center.requestAuthorization(options: [.alert, .sound, .badge])
        #endif
    }

    public func notify(decision: NotificationDecision) async {
        await BackgroundRefreshManager.shared.dispatchNotification(decision, bundleIdentifier: "global")
    }

    public func notify(decision: NotificationDecision, bundleIdentifier: String) async {
        await requestAuthorizationIfNeeded()
        await BackgroundRefreshManager.shared.dispatchNotification(decision, bundleIdentifier: bundleIdentifier)
    }

    public func cancelNotifications(for bundleIdentifier: String) async {
        BackgroundRefreshManager.shared.cancelNotifications(for: bundleIdentifier)
    }
}
