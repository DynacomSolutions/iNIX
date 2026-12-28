import CCompanion
import Foundation
import InixCompanionCore

struct DeveloperServices: Sendable {
    let provider: Anisette
    let token: DeveloperToken

    private func request(_ action: String, fields: [String: Any], headers: Headers) async throws -> [String: Any] {
        let version = "QH65B2"
        let client = "XABBG36SBA"
        guard let url = URL(string: "https://developerservices2.apple.com/services/\(version)/\(action).action?clientId=\(client)")
        else { throw DriverError.invalidURL }
        var http = headers
        http["Content-Type"] = "text/x-xml-plist"
        http["Accept"] = "text/x-xml-plist"
        http["X-Apple-App-Info"] = GrandSlam.app
        http["X-Apple-I-Identity-Id"] = token.adsid
        http["X-Apple-GS-Token"] = token.token
        http["User-Agent"] = "Xcode"
        http["X-Xcode-Version"] = GrandSlam.version
        var params = fields
        params["clientId"] = client
        params["protocolVersion"] = version
        params["requestId"] = UUID().uuidString
        params["userLocale"] = ["en_US"]
        if action.hasPrefix("ios/") { params["DTDK_Platform"] = "ios" }
        let response = try await provider.transport.request(url, headers: http, body: Data.plist(params)).plist()
        guard let result = response["resultCode"], let code = Int(String(describing: result)) else {
            throw DriverError.invalidResponse
        }
        guard code == 0 else { throw DriverError.developer(code) }
        return response
    }

    func checkTeam(_ team: String, headers: Headers) async throws {
        let response = try await request("listTeams", fields: [:], headers: headers)
        guard let teams = response["teams"] as? [[String: Any]], teams.contains(where: { item in
            guard item["teamId"] as? String == team, item["status"] as? String == "active",
                  item["type"] as? String == "Individual",
                  let memberships = item["memberships"] as? [[String: Any]], memberships.count == 1,
                  let membership = memberships[0]["name"] as? String else { return false }
            return membership.localizedCaseInsensitiveContains("free")
        }) else { throw DriverError.setupMismatch }
    }

    func certificate(for setup: Setup, through date: Date) async throws -> Data {
        let csr = try Data(copying: setup.privateKey.borrowed(inix_csr))
        let response = try await request("ios/submitDevelopmentCSR", fields: [
            "teamId": setup.team, "machineId": UUID().uuidString, "machineName": "iNIX Companion",
            "csrContent": String(decoding: csr, as: UTF8.self)
        ], headers: provider.headers())
        let cert = try response.dict("certRequest").bytes("certContent")
        guard setup.validIdentity(cert, through: date) else { throw DriverError.identity }
        return cert
    }

    func profile(for product: Product, setup: Setup) async throws -> Data {
        let response = try await request("ios/downloadTeamProvisioningProfile", fields: [
            "teamId": setup.team, "appIdId": product.appId, "deviceIds": [setup.deviceId]
        ], headers: provider.headers())
        return try response.dict("provisioningProfile").bytes("encodedProfile")
    }
}

/// The Apple credential and developer token are only ever persisted in the
/// device-only Keychain. A challenge exists only while the user signs in.
actor DeveloperAccount: AnisetteClient, DeveloperServicesClient {
    private struct Session: Codable {
        let login: Login
        let token: DeveloperToken
    }

    private static let account = "developer.session"
    private let transport: Transport
    private let storage: SetupStorage
    private let trust: ProfileTrust
    private let clock: @Sendable () -> Date
    private var provider: Anisette?
    private var pending: (Login, GrandSlam, GrandSlam.Challenge)?
    private var renewing: Task<Data, Error>?
    // An actor can accept signOut while it awaits Apple. An older response
    // must never save a credential after sign-out or a different setup.
    private var session = UUID()

    private func checkSession(_ id: UUID) throws {
        try Task.checkCancellation()
        guard session == id else { throw DriverError.account }
    }

    init(transport: Transport, storage: SetupStorage, trust: ProfileTrust,
         clock: @escaping @Sendable () -> Date = { Date() }) {
        self.transport = transport
        self.storage = storage
        self.trust = trust
        self.clock = clock
    }

    nonisolated var signedIn: Bool { storage.store.data(forAccount: Self.account) != nil }

    private func anisette(_ url: URL) async throws -> Anisette {
        if let provider, provider.base == url { return provider }
        let client = try await Anisette(base: url, transport: transport, store: storage.store)
        provider = client
        return client
    }

    func signIn(_ login: Login, url: URL) async throws -> Bool {
        pending = nil
        session = UUID()
        let id = session
        let auth = try await GrandSlam(provider: anisette(url))
        try checkSession(id)
        switch try await auth.authenticate(login, headers: auth.provider.headers()) {
        case .authenticated(let token):
            try await accept(login, token: token, provider: auth.provider, session: id)
            return true
        case .secondary(let challenge):
            try checkSession(id)
            try await auth.secondary(challenge)
            try checkSession(id)
            pending = (login, auth, challenge)
            return false
        }
    }

    func verify(_ code: String) async throws {
        guard let (login, auth, challenge) = pending else { throw DriverError.account }
        let id = session
        try await auth.secondary(challenge, code: code)
        try checkSession(id)
        guard case .authenticated(let token) = try await auth.authenticate(login, headers: auth.provider.headers())
        else { throw DriverError.authentication }
        try await accept(login, token: token, provider: auth.provider, session: id)
        pending = nil
    }

    private func accept(_ login: Login, token: DeveloperToken, provider: Anisette, session id: UUID) async throws {
        try checkSession(id)
        let setup = try storage.load()
        try await DeveloperServices(provider: provider, token: token)
            .checkTeam(setup.team, headers: provider.headers())
        try checkSession(id)
        try storage.store.save(Session(login: login, token: token), as: Self.account)
    }

    func signOut() {
        session = UUID()
        renewing?.cancel()
        renewing = nil
        pending = nil
        provider = nil
        storage.store.delete(account: Self.account)
    }

    func fetchHeaders(from anisetteURL: URL) async throws -> Headers {
        guard signedIn else { throw DriverError.account }
        return try await anisette(anisetteURL).headers()
    }

    private func client(for team: String, headers: Headers, now: Date) async throws -> DeveloperServices {
        let id = session
        guard let provider, let saved = storage.store.read(Session.self, from: Self.account) else {
            throw DriverError.account
        }
        if saved.token.expires > now {
            let client = DeveloperServices(provider: provider, token: saved.token)
            do {
                try await client.checkTeam(team, headers: headers)
                return client
            } catch DriverError.http(401) {
                // The server can invalidate a token before its advertised expiry.
            } catch DriverError.developer(-20101) {
                // Invalid credentials. Authenticate once, without prompting for 2FA.
            }
        }
        try checkSession(id)
        let auth = GrandSlam(provider: provider)
        guard case .authenticated(let token) = try await auth.authenticate(saved.login, headers: provider.headers())
        else { throw DriverError.codeRequired }
        try await accept(saved.login, token: token, provider: provider, session: id)
        return DeveloperServices(provider: provider, token: token)
    }

    nonisolated static func certificateAccount(_ setup: Setup) throws -> String {
        try "developer.certificate." + setup.certificate.sha256().hex
    }

    nonisolated func savedCertificate(_ setup: Setup) throws -> Data {
        try storage.store.data(forAccount: Self.certificateAccount(setup)) ?? setup.certificate
    }

    private func identity(_ setup: Setup, client: DeveloperServices, now: Date) async throws -> Data {
        let date = now.addingTimeInterval(RefreshPolicyConstants.freeTeamProfileLifetime)
        let saved = try savedCertificate(setup)
        if setup.validIdentity(saved, through: date) { return saved }
        if let renewing { return try await renewing.value }
        // Concurrent app refreshes share one CSR. Never revoke another development identity.
        let id = session
        let task = Task { try await client.certificate(for: setup, through: date) }
        renewing = task
        defer { if id == session { renewing = nil } }
        let certificate = try await task.value
        try checkSession(id)
        guard try storage.store.setData(certificate, forAccount: Self.certificateAccount(setup))
        else { throw DriverError.keychain }
        return certificate
    }

    func renewProfile(for app: ManagedAppRecord, anisetteHeaders: Headers, now: Date) async throws -> RenewedProfileResult {
        let id = session
        let setup = try storage.load()
        let product = try setup.product(for: app.id)
        guard app.teamIdentifier == setup.team else { throw DriverError.setupMismatch }
        let service = try await client(for: setup.team, headers: anisetteHeaders, now: now)
        try checkSession(id)
        let certificate = try await identity(setup, client: service, now: now)
        try checkSession(id)
        let raw = try await service.profile(for: product, setup: setup)
        try checkSession(id)
        // Apple may issue the profile after the refresh started. Evaluate
        // both validity boundaries when the signed response arrives.
        return try trust.validate(raw, setup: setup, product: product, certificate: certificate, now: clock())
    }
}
