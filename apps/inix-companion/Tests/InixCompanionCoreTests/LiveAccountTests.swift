import Foundation
import InixCompanionCore
@testable import InixCompanionLive
import XCTest

final class TestVault: CredentialStore, @unchecked Sendable {
    private let lock = NSLock()
    private var values = [String: Data]()

    func data(forAccount account: String) -> Data? {
        lock.lock()
        defer { lock.unlock() }
        return values[account]
    }

    func setData(_ data: Data, forAccount account: String) -> Bool {
        lock.lock()
        defer { lock.unlock() }
        values[account] = data
        return true
    }

    func delete(account: String) {
        lock.lock()
        defer { lock.unlock() }
        values[account] = nil
    }
}

private actor ADISocket: WebSocket {
    private var frames: [Headers] = [
        ["result": "GiveIdentifier"], ["result": "Wait"], ["result": "GiveStartProvisioningData"],
        ["result": "CurrentlyStartingProvisioning"], ["result": "GiveEndProvisioningData", "cpim": "challenge"],
        ["result": "CurrentlyEndingProvisioning"], ["result": "ProvisioningSuccess", "adi_pb": "YWRp"]
    ]
    private(set) var identifier: String?
    private(set) var replies = 0

    func receive() throws -> Data {
        guard !frames.isEmpty else { throw DriverError.anisette }
        return try JSONEncoder().encode(frames.removeFirst())
    }

    func send(_ data: Data) throws {
        let reply = try JSONDecoder().decode(Headers.self, from: data)
        switch replies {
        case 0:
            identifier = try XCTUnwrap(reply["identifier"])
            XCTAssertEqual(Data(base64Encoded: identifier ?? "")?.count, 16)
        case 1: XCTAssertEqual(reply, ["spim": "start"])
        case 2: XCTAssertEqual(reply, ["ptm": "finish", "tk": "ticket"])
        default: XCTFail("Extra reply")
        }
        replies += 1
    }

    nonisolated func close() {}
}

actor TestTransport: Transport {
    static let base = URL(string: "https://anisette.example.org/prefix")!
    static let endpoints = ["gsService", "midStartProvisioning", "midFinishProvisioning",
                            "trustedDeviceSecondaryAuth", "validateCode"]
    private let adi = ADISocket()
    private let profile: Data
    private let transcript: Data?
    private let membership: String
    private let invalidHeader: Bool
    private let certificate: Data?
    private var teamHook: (@Sendable () async -> Void)?
    private(set) var actions: [String] = []
    private var otp = 0

    init(profile: Data = Data(), transcript: Data? = nil, membership: String = "Free",
         invalidHeader: Bool = false, certificate: Data? = nil) {
        self.profile = profile
        self.transcript = transcript
        self.membership = membership
        self.invalidHeader = invalidHeader
        self.certificate = certificate
    }

    func onNextTeamRequest(_ action: @escaping @Sendable () async -> Void) { teamHook = action }

    nonisolated func socket(_ url: URL) throws -> WebSocket {
        XCTAssertEqual(url.absoluteString, "wss://anisette.example.org/prefix/v3/provisioning_session")
        return adi
    }

    func request(_ url: URL, headers: Headers, body: Data?) async throws -> Data {
        actions.append(url.lastPathComponent)
        XCTAssertEqual(url.scheme, "https")
        if url.host == Self.base.host {
            XCTAssertNil(headers["X-Apple-GS-Token"])
            XCTAssertNil(headers["X-Apple-Identity-Token"])
            XCTAssertNil(headers["security-code"])
            switch url.path {
            case "/prefix/v3/client_info":
                XCTAssertNil(body)
                return try JSONEncoder().encode(["client_info": "device", "user_agent": "agent"])
            case "/prefix/v3/get_headers":
                let sent = try JSONDecoder().decode(Headers.self, from: XCTUnwrap(body))
                let identifier = await adi.identifier
                let count = await adi.replies
                XCTAssertEqual(count, 3)
                XCTAssertEqual(sent, ["identifier": identifier ?? "", "adi_pb": "YWRp"])
                otp += 1
                return try JSONEncoder().encode(["X-Apple-I-MD": invalidHeader ? "x\nbad" : "otp-\(otp)",
                                                 "X-Apple-I-MD-M": "machine", "X-Apple-I-MD-RINFO": "7",
                                                 "Authorization": "ignored", "User-Agent": "ignored"])
            default: throw DriverError.invalidURL
            }
        }
        if url.host == "developerservices2.apple.com" {
            XCTAssertEqual(headers["X-Apple-I-Identity-Id"], "fixture-account")
            XCTAssertEqual(headers["X-Apple-GS-Token"], "fixture-token")
            XCTAssertNotNil(headers["X-Apple-I-MD"])
            let params = try XCTUnwrap(body).plist()
            XCTAssertEqual(try params.string("protocolVersion"), "QH65B2")
            switch url.lastPathComponent {
            case "listTeams.action":
                let hook = teamHook
                teamHook = nil
                await hook?()
                let team: [String: Any] = ["teamId": "A123BC456D", "type": "Individual", "status": "active",
                                           "memberships": [["name": membership]]]
                return try Data.plist(["resultCode": 0, "teams": [team]])
            case "submitDevelopmentCSR.action":
                XCTAssertEqual(try params.string("teamId"), "A123BC456D")
                // A PEM request contains newlines, unlike a token or a header.
                let csr = try XCTUnwrap(params["csrContent"] as? String)
                XCTAssertTrue(csr.hasPrefix("-----BEGIN CERTIFICATE REQUEST-----"))
                XCTAssertFalse(csr.contains("PRIVATE KEY"))
                return try Data.plist(["resultCode": 0, "certRequest": ["certContent": XCTUnwrap(certificate)]])
            case "downloadTeamProvisioningProfile.action":
                XCTAssertEqual(try params.string("appIdId"), Product.probe)
                XCTAssertEqual(try params.string("teamId"), "A123BC456D")
                XCTAssertEqual(params["deviceIds"] as? [String], ["test-phone"])
                XCTAssertEqual(try params.string("DTDK_Platform"), "ios")
                return try Data.plist(["resultCode": "0", "provisioningProfile": ["encodedProfile": profile]])
            default: throw DriverError.invalidResponse
            }
        }
        XCTAssertEqual(url.host, "gsa.apple.com")
        let fields = try body?.plist().dict("Request")
        switch url.lastPathComponent {
        case "lookup":
            let urls = Dictionary(uniqueKeysWithValues: Self.endpoints.map { ($0, "https://gsa.apple.com/" + $0) })
            return try Data.plist(["urls": urls])
        case "midStartProvisioning":
            XCTAssertTrue(fields?.isEmpty == true)
            return try Data.plist(["Response": ["spim": "start"]])
        case "midFinishProvisioning":
            XCTAssertEqual(try fields?.string("cpim"), "challenge")
            return try Data.plist(["Response": ["ptm": "finish", "tk": "ticket"]])
        case "trustedDeviceSecondaryAuth", "validateCode":
            XCTAssertNil(body)
            XCTAssertEqual(headers["X-Apple-Identity-Token"],
                           Data("fixture-account:fixture-idms".utf8).base64EncodedString())
            if url.lastPathComponent == "validateCode" {
                XCTAssertEqual(headers["security-code"], "123456")
                return try Data.plist(["Response": ["Status": ["ec": 0]]])
            }
            XCTAssertNil(headers["security-code"])
            return Data()
        case "gsService":
            let fields = try XCTUnwrap(fields)
            let operation = try fields.string("o")
            let values = try XCTUnwrap(transcript).plist()
            XCTAssertNil(fields["password"])
            XCTAssertEqual(try fields.dict("cpd").string("X-Apple-I-MD"), headers["X-Apple-I-MD"])
            switch operation {
            case "init":
                XCTAssertEqual(try fields.bytes("A2k"), try values.bytes("A"))
                XCTAssertEqual(fields["ps"] as? [String], ["s2k", "s2k_fo"])
            case "complete":
                XCTAssertEqual(try fields.bytes("M1"), try values.bytes("proof"))
                XCTAssertEqual(try fields.string("c"), "cookie")
            case "apptokens":
                XCTAssertEqual(try fields.bytes("checksum"), try values.bytes("checksum"))
                XCTAssertEqual(try fields.string("t"), "fixture-idms")
                XCTAssertEqual(fields["app"] as? [String], [GrandSlam.app])
            default: throw DriverError.invalidResponse
            }
            var result = try values.dict(operation)
            result["Status"] = ["ec": 0]
            return try Data.plist(["Response": result])
        default: throw DriverError.invalidURL
        }
    }
}

final class LiveAccountTests: XCTestCase, @unchecked Sendable {
    func testProvisionADIOnceAndRefreshOnlyAllowedHeaders() async throws {
        let store = TestVault()
        let transport = TestTransport()
        let first = try await Anisette(base: TestTransport.base, transport: transport, store: store)
        let headers = try await first.headers()
        XCTAssertEqual(headers["X-Apple-I-MD"], "otp-1")
        XCTAssertEqual(headers["User-Agent"], "agent")
        XCTAssertNil(headers["Authorization"])
        let second = try await Anisette(base: TestTransport.base, transport: transport, store: store)
        let next = try await second.headers()
        XCTAssertEqual(next["X-Apple-I-MD"], "otp-2")
        XCTAssertEqual(headers["X-Mme-Device-Id"], next["X-Mme-Device-Id"])
        let actions = await transport.actions
        XCTAssertEqual(actions.filter { $0 == "midStartProvisioning" }.count, 1)
    }

    func testRejectBadHeadersAndUnexpectedAppleEndpoints() async throws {
        let client = try await Anisette(base: TestTransport.base, transport: TestTransport(invalidHeader: true),
                                        store: TestVault())
        do {
            _ = try await client.headers()
            XCTFail("Accepted a control character")
        } catch { XCTAssertEqual(error as? DriverError, .invalidResponse) }
        for bad in ["https://apple.com.example.org", "http://gsa.apple.com", "https://gsa.apple.com:8443",
                    "https://x@gsa.apple.com"] {
            let urls = Dictionary(uniqueKeysWithValues: TestTransport.endpoints.map { ($0, bad) })
            XCTAssertThrowsError(try AppleEndpoints(data: Data.plist(["urls": urls])))
        }
    }

    func testRejectPaidTeamBeforeRenewal() async throws {
        let transport = TestTransport(membership: "Developer Program")
        let provider = try await Anisette(base: TestTransport.base, transport: transport, store: TestVault())
        let token = DeveloperToken(adsid: "fixture-account", token: "fixture-token", expires: Date.distantFuture)
        do {
            try await DeveloperServices(provider: provider, token: token)
                .checkTeam("A123BC456D", headers: provider.headers())
            XCTFail("Accepted a paid team")
        } catch { XCTAssertEqual(error as? DriverError, .setupMismatch) }
    }

    func testSecondaryAuthenticationUsesOnlyAppleAndSixDigits() async throws {
        let transport = TestTransport()
        let client = try await GrandSlam(provider: Anisette(base: TestTransport.base, transport: transport,
                                                          store: TestVault()))
        let challenge = GrandSlam.Challenge(adsid: "fixture-account", idms: "fixture-idms")
        try await client.secondary(challenge)
        do {
            try await client.secondary(challenge, code: "１２３４５６")
            XCTFail("Accepted non-ASCII code")
        } catch { XCTAssertEqual(error as? DriverError, .invalidCode) }
        try await client.secondary(challenge, code: "123456")
        let actions = await transport.actions
        XCTAssertEqual(actions.filter { $0 == "validateCode" }.count, 1)
    }
}
