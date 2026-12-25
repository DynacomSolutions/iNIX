import CryptoKit
import Foundation

// CryptoKit: hash, HMAC, AES-GCM and ChaChaPoly (tamper rejection), HKDF, Curve25519 signing, P-256 key agreement, Secure Enclave availability.
func runProbe() async {
    let data = Data("payload".utf8)
    let digest = SHA256.hash(data: data).map { String(format: "%02x", $0) }.joined()
    let key = SymmetricKey(size: .bits256)
    let mac = HMAC<SHA256>.authenticationCode(for: data, using: key)
    print(digest, HMAC<SHA256>.isValidAuthenticationCode(mac, authenticating: data, using: key))

    if let box = try? AES.GCM.seal(data, using: key), let combined = box.combined {
        var tampered = combined
        tampered[tampered.count - 1] ^= 1
        let rejected = (try? AES.GCM.SealedBox(combined: tampered)).flatMap { try? AES.GCM.open($0, using: key) } == nil
        print(rejected, (try? AES.GCM.open(AES.GCM.SealedBox(combined: combined), using: key)) == data)
    }
    _ = try? ChaChaPoly.seal(data, using: key)
    _ = HKDF<SHA256>.deriveKey(inputKeyMaterial: key, salt: Data(), info: Data("probe".utf8), outputByteCount: 32)

    let signer = Curve25519.Signing.PrivateKey()
    print(signer.publicKey.isValidSignature((try? signer.signature(for: data)) ?? Data(), for: data))
    let a = P256.KeyAgreement.PrivateKey(), b = P256.KeyAgreement.PrivateKey()
    _ = try? a.sharedSecretFromKeyAgreement(with: b.publicKey)
    print(SecureEnclave.isAvailable)
}
