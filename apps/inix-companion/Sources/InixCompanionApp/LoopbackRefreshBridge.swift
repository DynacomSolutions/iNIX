import Foundation
import InixCompanionCore
import InixCompanionLive
#if canImport(Security)
import Security
#endif
#if canImport(UserNotifications)
import UserNotifications
#endif

/// Minimal Keychain-backed credential adapter for pairing/account secrets on Apple platforms.
public final class KeychainCredentialStore: CredentialStore {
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
        let update = [kSecValueData as String: data] as CFDictionary
        let status = SecItemUpdate(query as CFDictionary, update)
        if status != errSecItemNotFound { return status == errSecSuccess }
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
