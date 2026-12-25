import Foundation
import Security

// Keychain Services: add/copy/update/delete with an access group (entitlement keychain-access-groups), data-protection keychain,
// biometric access control (needs NSFaceIDUsageDescription) and the errSec cases an app has to handle.
func keychainProbe() {
    // The team prefix of the signature, from Info.plist (Apple's pattern); "TEAMID0000." only when the bundle does not carry the key.
    let prefix = Bundle.main.object(forInfoDictionaryKey: "AppIdentifierPrefix") as? String ?? "TEAMID0000."
    let base: [String: Any] = [
        kSecClass as String: kSecClassGenericPassword,
        kSecAttrService as String: "uk.co.dynacom.inix.persistnet",
        kSecAttrAccount as String: "token",
        kSecAttrAccessGroup as String: prefix + "uk.co.dynacom.inix.persistnet",
        kSecUseDataProtectionKeychain as String: true,
    ]
    var access: Unmanaged<CFError>?
    let control = SecAccessControlCreateWithFlags(nil, kSecAttrAccessibleWhenPasscodeSetThisDeviceOnly, .biometryAny, &access)
    var add = base
    add[kSecValueData as String] = Data("secret".utf8)
    if let control { add[kSecAttrAccessControl as String] = control } else { add[kSecAttrAccessible as String] = kSecAttrAccessibleAfterFirstUnlock }
    let added = SecItemAdd(add as CFDictionary, nil)
    print("SecItemAdd", added)
    switch added {
    case errSecSuccess, errSecDuplicateItem:
        SecItemUpdate(base as CFDictionary, [kSecValueData as String: Data("new".utf8)] as CFDictionary)
    case errSecMissingEntitlement: print("signed without keychain-access-groups")
    case errSecInteractionNotAllowed: print("device locked")
    default: break
    }
    var out: CFTypeRef?
    var query = base
    query[kSecReturnData as String] = true
    query[kSecMatchLimit as String] = kSecMatchLimitOne
    let status = SecItemCopyMatching(query as CFDictionary, &out)
    print(status == errSecItemNotFound, status == errSecAuthFailed, status == errSecUserCanceled, (out as? Data)?.count ?? 0)
    SecItemDelete(base as CFDictionary)
}
func runProbe() async { keychainProbe() }
