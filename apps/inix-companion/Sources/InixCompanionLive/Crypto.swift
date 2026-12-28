import CCompanion
import Foundation

enum DriverError: Error, LocalizedError, Equatable {
    case setup, pairing, tunnel, channel, badFrame, service, install, setupMismatch
    case account, codeRequired, invalidCode, authentication, anisette, invalidURL, invalidResponse
    case keychain, crypto, profile, identity, signing, signature, archive, unexpectedApp
    case http(Int), developer(Int)

    var errorDescription: String? {
        switch self {
        case .setup: return "Check the USB setup file and transfer passphrase."
        case .pairing: return "Import a valid pairing record for this device."
        case .tunnel: return "Start the local VPN and check the tunnel address."
        case .channel: return "Lost the paired connection to the device."
        case .badFrame: return "The device returned an invalid response."
        case .service: return "The device refused to start the requested service."
        case .install: return "iOS did not confirm the app update. Check Developer Mode and the app slot limit."
        case .setupMismatch: return "The USB setup belongs to another team, app or device."
        case .account: return "Sign in to your Apple Account in Settings."
        case .codeRequired: return "Complete two-factor authentication in Settings."
        case .invalidCode: return "Check the six-digit verification code."
        case .authentication: return "Apple authentication failed. Sign in again in Settings."
        case .anisette: return "Check the Anisette v3 server and network connection."
        case .invalidURL: return "Use an HTTPS server base URL without credentials, query or fragment."
        case .invalidResponse: return "The service returned an invalid response."
        case .keychain: return "Unlock the device and try again. Keychain access failed."
        case .crypto: return "Could not authenticate the data."
        case .profile: return "The profile signature, validity or app permissions did not match."
        case .identity: return "The development certificate does not match this team and key."
        case .signing: return "Could not sign the app with the development identity."
        case .signature: return "The app signature or sealed files did not verify."
        case .archive: return "Invalid companion IPA."
        case .unexpectedApp: return "The USB setup does not include this app."
        case .http(let code): return "The service returned HTTP \(code)."
        case .developer(let code): return "Apple Developer Services rejected the request (code \(code))."
        }
    }
}

extension Data {
    var hex: String { map { String(format: "%02x", $0) }.joined() }

    func borrowed<T>(_ body: (inix_bytes) throws -> T) rethrows -> T {
        try withUnsafeBytes { buffer in
            try body(inix_bytes(data: buffer.bindMemory(to: UInt8.self).baseAddress, len: buffer.count))
        }
    }

    init(copying output: inix_output) throws {
        defer { inix_free(output) }
        guard let start = output.data, output.len > 0 else { throw DriverError.crypto }
        self.init(bytes: start, count: output.len)
    }

    func sha256() throws -> Data { try Data(copying: borrowed(inix_sha256)) }

    func authenticates(_ other: Data) -> Bool {
        borrowed { left in other.borrowed { inix_equal(left, $0) == 1 } }
    }

    func hmac(_ message: Data) throws -> Data {
        try Data(copying: borrowed { key in message.borrowed { inix_hmac(key, $0) } })
    }

    func derivedKey(salt: Data, iterations: Int) throws -> Data {
        guard let rounds = Int32(exactly: iterations), rounds > 0 else { throw DriverError.crypto }
        return try Data(copying: borrowed { password in salt.borrowed { inix_kdf(password, $0, rounds) } })
    }

    func openGCM(key: Data, iv: Data, aad: Data) throws -> Data {
        try Data(copying: key.borrowed { k in iv.borrowed { nonce in
            aad.borrowed { header in borrowed { inix_gcm_open(k, nonce, header, $0) } }
        } })
    }

    func openCBC(key: Data, iv: Data) throws -> Data {
        try Data(copying: key.borrowed { k in iv.borrowed { nonce in
            borrowed { inix_cbc_open(k, nonce, $0) }
        } })
    }

    mutating func appendLE<T: FixedWidthInteger>(_ value: T) {
        Swift.withUnsafeBytes(of: value.littleEndian) { append(contentsOf: $0) }
    }

    func little<T: FixedWidthInteger>(_ offset: Int, as: T.Type = T.self) throws -> T {
        guard offset >= 0, offset <= count - MemoryLayout<T>.size else { throw DriverError.badFrame }
        return withUnsafeBytes { $0.loadUnaligned(fromByteOffset: offset, as: T.self).littleEndian }
    }

    func plist() throws -> [String: Any] {
        guard let object = try? PropertyListSerialization.propertyList(from: self, format: nil) as? [String: Any]
        else { throw DriverError.invalidResponse }
        return object
    }

    static func plist(_ object: [String: Any], format: PropertyListSerialization.PropertyListFormat = .xml) throws -> Data {
        try PropertyListSerialization.data(fromPropertyList: object, format: format, options: 0)
    }
}

extension Dictionary where Key == String, Value == Any {
    func string(_ name: String) throws -> String {
        guard let value = self[name] as? String, !value.isEmpty,
              !value.unicodeScalars.contains(where: { CharacterSet.controlCharacters.contains($0) }) else {
            throw DriverError.invalidResponse
        }
        return value
    }

    func bytes(_ name: String) throws -> Data {
        guard let data = self[name] as? Data, !data.isEmpty else { throw DriverError.invalidResponse }
        return data
    }

    func dict(_ name: String) throws -> [String: Any] {
        guard let value = self[name] as? [String: Any] else { throw DriverError.invalidResponse }
        return value
    }
}

public protocol CredentialStore: Sendable {
    func data(forAccount account: String) -> Data?
    func setData(_ data: Data, forAccount account: String) -> Bool
    func delete(account: String)
}

extension CredentialStore {
    func save<T: Encodable>(_ value: T, as name: String) throws {
        let data = try PropertyListEncoder().encode(value)
        guard setData(data, forAccount: name) else { throw DriverError.keychain }
    }

    func read<T: Decodable>(_ type: T.Type, from name: String) -> T? {
        guard let data = data(forAccount: name) else { return nil }
        return try? PropertyListDecoder().decode(type, from: data)
    }
}
