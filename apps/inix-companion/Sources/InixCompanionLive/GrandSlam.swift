import CCompanion
import Foundation

struct Login: Codable, Sendable {
    let account: String
    let password: String
}

struct DeveloperToken: Codable, Sendable {
    let adsid: String
    let token: String
    let expires: Date
}

struct GrandSlam: Sendable {
    static let app = "com.apple.gs.xcode.auth"
    static let version = "16.2 (16C5032a)"
    private static let protocols = ["s2k", "s2k_fo"]

    struct Challenge: Sendable {
        let adsid: String
        let idms: String
    }

    enum Result: Sendable {
        case authenticated(DeveloperToken)
        case secondary(Challenge)
    }

    let provider: Anisette

    private func exchange(_ request: [String: Any], headers: Headers) async throws -> [String: Any] {
        var fields = request
        var client: [String: Any] = ["bootstrap": true, "icscrec": true, "pbe": false,
                                     "prkgen": true, "svct": "iCloud", "capp": "Xcode", "loc": "en_US"]
        for (name, value) in headers where name.hasPrefix("X-") { client[name] = value }
        fields["cpd"] = client
        let body = try Data.plist(["Header": ["Version": "1.0.1"], "Request": fields])
        var http = headers
        http["Accept"] = "*/*"
        http["Content-Type"] = "text/x-xml-plist"
        let raw = try await provider.transport.request(provider.endpoints.service, headers: http, body: body)
        let response = try raw.plist().dict("Response")
        let status = try response.dict("Status")
        guard let code = status["ec"] as? Int,
              code == 0 || (code == -22421 && request["o"] as? String == "complete") else {
            throw DriverError.authentication
        }
        return response
    }

    /// A fresh private value for each exchange. The SRP transcript includes
    /// both the selected password scheme and the encrypted login data.
    func authenticate(_ login: Login, headers: Headers) async throws -> Result {
        var generator = SystemRandomNumberGenerator()
        let secret = Data((0..<32).map { _ in UInt8.random(in: .min ... .max, using: &generator) })
        return try await authenticate(login, headers: headers, secret: secret)
    }

    func authenticate(_ login: Login, headers: Headers, secret: Data) async throws -> Result {
        guard !login.account.isEmpty, !login.password.isEmpty else { throw DriverError.account }
        let publicKey = try Data(copying: secret.borrowed(inix_srp_public))
        let start = try await exchange(["o": "init", "ps": Self.protocols, "A2k": publicKey,
                                        "u": login.account], headers: headers)
        let scheme = try start.string("sp")
        // Same PBKDF2 input constraints as the USB client's GrandSlam parser.
        guard Self.protocols.contains(scheme), let iterations = start["i"] as? Int,
              (1...1_000_000).contains(iterations) else { throw DriverError.authentication }
        let salt = try start.bytes("s")
        let server = try start.bytes("B")
        let password = try Data(login.password.utf8).sha256()
        let input = scheme == "s2k" ? password : Data(password.hex.utf8)
        let passkey = try input.derivedKey(salt: salt, iterations: iterations)
        let proof = try Data(copying: secret.borrowed { a in
            Data(login.account.utf8).borrowed { user in passkey.borrowed { pass in
                salt.borrowed { s in server.borrowed { inix_srp_proof(a, user, pass, s, $0) } }
            } }
        })
        guard proof.count == 96 else { throw DriverError.authentication }
        let session = Data(proof.prefix(32))
        let finish = try await exchange(["o": "complete", "u": login.account,
                                         "c": start.string("c"), "M1": Data(proof[32..<64])],
                                        headers: provider.headers())
        let encrypted = try finish.bytes("spd")
        guard try Data(proof.suffix(32)).authenticates(finish.bytes("M2")),
              let length = UInt32(exactly: encrypted.count) else { throw DriverError.authentication }
        var transcript = Data((Self.protocols.joined(separator: ",") + "||" + scheme + "|").utf8)
        transcript.appendLE(length)
        transcript.append(encrypted)
        transcript.append(0x7c)
        if finish["sc"] != nil {
            guard let sc = finish["sc"] as? Data, let size = UInt32(exactly: sc.count) else {
                throw DriverError.authentication
            }
            transcript.appendLE(size)
            transcript.append(sc)
        }
        transcript.append(0x7c)
        let mac = try session.hmac(Data("HMAC key:".utf8)).hmac(transcript.sha256())
        guard try mac.authenticates(finish.bytes("np")) else { throw DriverError.authentication }
        let key = try session.hmac(Data("extra data key:".utf8))
        let iv = try session.hmac(Data("extra data iv:".utf8)).prefix(16)
        let spd = try encrypted.openCBC(key: key, iv: iv).plist()
        let status = try finish.dict("Status")
        let id = try Challenge(adsid: spd.string("adsid"), idms: spd.string("GsIdmsToken"))
        if spd["status-code"] as? Int == 409 || spd["hsc"] as? Int == 409 ||
            status["ec"] as? Int == -22421 || ["secondaryAuth", "trustedDeviceSecondaryAuth"]
                .contains(status["au"] as? String ?? "") {
            return .secondary(id)
        }
        guard let code = spd["status-code"] as? Int, (200...299).contains(code) else {
            throw DriverError.authentication
        }
        let sk = try spd.bytes("sk")
        let checksum = try sk.hmac(Data(("apptokens" + id.adsid + Self.app).utf8))
        let token = try await exchange(["o": "apptokens", "u": id.adsid, "app": [Self.app],
                                        "c": spd.bytes("c"), "t": id.idms, "checksum": checksum],
                                       headers: provider.headers())
        let sealed = try token.bytes("et")
        guard sealed.count > 3 + 16 + 16 else { throw DriverError.authentication }
        let data = try Data(sealed.dropFirst(19)).openGCM(
            key: sk, iv: Data(sealed[3..<19]), aad: Data(sealed.prefix(3)))
        let result = try data.plist().dict("t").dict(Self.app)
        guard let expiry = result["expiry"] as? NSNumber else { throw DriverError.authentication }
        return try .authenticated(DeveloperToken(adsid: id.adsid, token: result.string("token"),
                                                 expires: Date(timeIntervalSince1970: expiry.doubleValue / 1000)))
    }

    /// Called by explicit foreground sign-in only. A background refresh never
    /// generates an unsolicited trusted-device prompt.
    func secondary(_ challenge: Challenge, code: String? = nil) async throws {
        var headers = try await provider.headers()
        headers["X-Apple-Identity-Token"] = Data((challenge.adsid + ":" + challenge.idms).utf8).base64EncodedString()
        headers["X-Apple-App-Info"] = Self.app
        headers["X-Xcode-Version"] = Self.version
        headers["Content-Type"] = "application/x-plist"
        headers["Accept"] = "application/x-buddyml"
        if let code {
            guard code.utf8.count == 6, code.utf8.allSatisfy({ (48...57).contains($0) }) else {
                throw DriverError.invalidCode
            }
            headers["security-code"] = code
        }
        let endpoint = code == nil ? provider.endpoints.trusted : provider.endpoints.validate
        let response = try await provider.transport.request(endpoint, headers: headers, body: nil)
        if code != nil && !response.isEmpty {
            let result = try response.plist()
            let body = result["Response"] as? [String: Any] ?? result
            let status = body["Status"] as? [String: Any] ?? body
            guard status["ec"] as? Int == 0 else { throw DriverError.invalidCode }
        }
    }
}
