import Foundation
import Security

struct KeychainError: Error { let status: OSStatus }

/// Generic-password items in the app's own keychain. A sandboxed app reaches its own items without an access group;
/// the data-protection keychain (kSecUseDataProtectionKeychain) and shared groups need keychain-access-groups plus a provisioning profile.
struct KeychainStore {
    let service: String

    private func query(_ account: String) -> [String: Any] {
        [kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: service, kSecAttrAccount as String: account]
    }

    func save(account: String, secret: Data) throws {
        let status = SecItemAdd(query(account).merging([kSecValueData as String: secret, kSecAttrAccessible as String: kSecAttrAccessibleWhenUnlocked]) { $1 } as CFDictionary, nil)
        if status == errSecDuplicateItem {
            let update = SecItemUpdate(query(account) as CFDictionary, [kSecValueData as String: secret] as CFDictionary)
            guard update == errSecSuccess else { throw KeychainError(status: update) }
        } else if status != errSecSuccess {
            throw KeychainError(status: status)
        }
    }

    func read(account: String) throws -> Data {
        var out: CFTypeRef?
        let status = SecItemCopyMatching(query(account).merging([kSecReturnData as String: true, kSecMatchLimit as String: kSecMatchLimitOne]) { $1 } as CFDictionary, &out)
        guard status == errSecSuccess, let data = out as? Data else { throw KeychainError(status: status) }
        return data
    }

    func delete(account: String) throws {
        let status = SecItemDelete(query(account) as CFDictionary)
        guard status == errSecSuccess || status == errSecItemNotFound else { throw KeychainError(status: status) }
    }
}
