import CCompanion
import Foundation
import InixCompanionCore

struct Product: Codable, Sendable {
    let name: String
    let identifier: String
    let appId: String
    let info: Data
    let executable: Data
    let profile: Data
    let icons: [String: Data]

    static let companion = "InixCompanionApp"
    static let probe = "InixRefreshProbe"
    static let bundles = [companion: "dev.dynacom.inix.companion", probe: "dev.dynacom.inix.probe"]
    static let allowedIconFiles: Set<String> = [
        "AppIcon60x60@2x.png",
        "AppIcon60x60@3x.png",
        "AppIcon76x76@2x~ipad.png",
    ]
    static let pngSignature = Data([0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A])

    init(
        name: String,
        identifier: String,
        appId: String,
        info: Data,
        executable: Data,
        profile: Data,
        icons: [String: Data] = [:]
    ) {
        self.name = name
        self.identifier = identifier
        self.appId = appId
        self.info = info
        self.executable = executable
        self.profile = profile
        self.icons = icons
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        self.name = try container.decode(String.self, forKey: .name)
        self.identifier = try container.decode(String.self, forKey: .identifier)
        self.appId = try container.decode(String.self, forKey: .appId)
        self.info = try container.decode(Data.self, forKey: .info)
        self.executable = try container.decode(Data.self, forKey: .executable)
        self.profile = try container.decode(Data.self, forKey: .profile)
        self.icons = try container.decodeIfPresent([String: Data].self, forKey: .icons) ?? [:]
    }

    func validate(team: String) throws {
        let plist = try info.plist()
        guard let bundle = Self.bundles[name], identifier == bundle + "." + team.lowercased(),
              !appId.isEmpty, plist["CFBundleExecutable"] as? String == name,
              plist["CFBundleIdentifier"] as? String == identifier, plist["CFBundlePackageType"] as? String == "APPL",
              executable.count >= 32, try executable.little(0, as: UInt32.self) == 0xfeedfacf,
              try executable.little(4, as: UInt32.self) == 0x0100000c,
              try executable.little(12, as: UInt32.self) == 2 else { throw DriverError.setupMismatch }
        for (iconName, iconData) in icons {
            guard Self.allowedIconFiles.contains(iconName),
                  iconData.starts(with: Self.pngSignature) else { throw DriverError.setupMismatch }
        }
    }
}

struct Setup: Codable, Sendable {
    let team: String
    let udid: String
    let deviceId: String
    let anisette: String
    let roots: [Data]
    let apps: [Product]
    let pairing: Data
    let privateKey: Data
    let certificate: Data

    func product(for identifier: String) throws -> Product {
        guard let product = apps.first(where: { $0.identifier == identifier }) else {
            throw DriverError.unexpectedApp
        }
        return product
    }

    func validIdentity(_ cert: Data, through date: Date) -> Bool {
        privateKey.borrowed { key in
            cert.borrowed { der in inix_identity_valid(key, der, team, Int64(date.timeIntervalSince1970)) == 1 }
        }
    }

    func validate(bundleID: String, trust: ProfileTrust, now: Date) throws -> [ManagedAppRecord] {
        guard !udid.isEmpty, !deviceId.isEmpty, team.utf8.count == 10,
              team.utf8.allSatisfy({ (65...90).contains($0) || (48...57).contains($0) }),
              apps.count == Product.bundles.count, Set(apps.map(\.name)) == Set(Product.bundles.keys),
              try product(for: bundleID).name == Product.companion,
              let url = URL(string: anisette), RefreshConfiguration.validateAnisetteURL(url),
              url.query == nil, url.fragment == nil else { throw DriverError.setupMismatch }
        _ = try PairingRecord(data: pairing)
        guard validIdentity(certificate, through: now) else { throw DriverError.identity }
        return try apps.map { product in
            try product.validate(team: team)
            let verified = try trust.validate(product.profile, setup: self, product: product,
                                              certificate: certificate, now: now)
            return ManagedAppRecord(bundleIdentifier: product.identifier,
                                    displayName: try product.info.plist().string("CFBundleDisplayName"),
                                    teamIdentifier: team, profileUUID: verified.profileUUID,
                                    installedAt: verified.creationDate, expiresAt: verified.expirationDate,
                                    isCompanion: product.name == Product.companion)
        }
    }
}

struct ProfileTrust: Sendable {
    let fingerprints: Set<String>
    static let apple = ProfileTrust(fingerprints: [
        "b0b1730ecbc7ff4505142c49f1295e6eda6bcaed7e2c68c5be91b5a11001f024",
        "c2b9b042dd57830e7d117dac55ac8ae19407d38e41d88f3215bc3a890444a050",
        "63343abfb89a6a03ebb57e9b3f5fa7be7c4f5c756f3017b3a8c488c3653e9179"
    ])

    func validate(_ raw: Data, setup: Setup, product: Product, certificate: Data, now: Date) throws -> RenewedProfileResult {
        let pins = try Set(setup.roots.map { try $0.sha256().hex })
        guard !pins.isEmpty, pins == fingerprints, pins.count == setup.roots.count else { throw DriverError.profile }
        // All DER buffers remain borrowed for the duration of CMS_verify.
        func verify(_ accumulated: [inix_bytes]) -> inix_output {
            if accumulated.count == setup.roots.count {
                return raw.borrowed { inix_verify_profile($0, accumulated, accumulated.count) }
            }
            return setup.roots[accumulated.count].borrowed { verify(accumulated + [$0]) }
        }
        guard let payload = try? Data(copying: verify([])).plist() else { throw DriverError.profile }
        let team = setup.team
        let appID = team + "." + product.identifier
        let ent = try payload.dict("Entitlements")
        guard let created = payload["CreationDate"] as? Date, let expires = payload["ExpirationDate"] as? Date,
              created <= now, expires > now,
              expires.timeIntervalSince(created) <= RefreshPolicyConstants.freeTeamProfileLifetime,
              payload["TeamIdentifier"] as? [String] == [team],
              (payload["ProvisionedDevices"] as? [String])?.contains(setup.udid) == true,
              (payload["DeveloperCertificates"] as? [Data])?.contains(certificate) == true,
              ent["application-identifier"] as? String == appID,
              ent["com.apple.developer.team-identifier"] as? String == team, ent["get-task-allow"] as? Bool == true,
              let groups = ent["keychain-access-groups"] as? [String],
              groups.contains(appID) || groups.contains(team + ".*") else { throw DriverError.profile }
        return try RenewedProfileResult(profileUUID: payload.string("UUID"), teamIdentifier: team,
                                        creationDate: created, expirationDate: expires, mobileprovisionData: raw)
    }

    static func entitlements(team: String, identifier: String) throws -> Data {
        let appID = team + "." + identifier
        return try Data.plist(["application-identifier": appID, "get-task-allow": true,
                               "com.apple.developer.team-identifier": team, "keychain-access-groups": [appID]])
    }
}

/// Keep the potentially large binaries encrypted in Application Support. Only
/// the derived key and the digest of the active file belong in the Keychain.
struct SetupStorage: Sendable {
    private struct Reference: Codable {
        let key: Data
        let digest: String
    }

    private static let magic = Data("INIXUSB1".utf8)
    private static let account = "usb.setup"
    let directory: URL
    let store: CredentialStore

    private func file(_ ref: Reference) -> URL {
        directory.appendingPathComponent(ref.digest + ".inixsetup")
    }

    var configured: Bool {
        guard let ref = store.read(Reference.self, from: Self.account) else { return false }
        return FileManager.default.fileExists(atPath: file(ref).path)
    }

    private static func open(_ data: Data, key: Data) throws -> Setup {
        guard data.count > 36 + 16, data.prefix(8) == magic,
              let plain = try? Data(data.dropFirst(36)).openGCM(key: key, iv: Data(data[24..<36]), aad: magic),
              let setup = try? PropertyListDecoder().decode(Setup.self, from: plain) else {
            throw DriverError.setup
        }
        return setup
    }

    func load() throws -> Setup {
        guard let ref = store.read(Reference.self, from: Self.account) else { throw DriverError.setup }
        let data = try Data(contentsOf: file(ref))
        guard try data.sha256().hex == ref.digest else { throw DriverError.setup }
        return try Self.open(data, key: ref.key)
    }

    func install(data: Data, passphrase: String, bundleID: String, repository: AppStoreRepository,
                 trust: ProfileTrust = .apple) throws -> URL {
        guard data.count > 36 + 16, data.prefix(8) == Self.magic, !passphrase.isEmpty else {
            throw DriverError.setup
        }
        let key = try Data(passphrase.utf8).derivedKey(salt: Data(data[8..<24]), iterations: 600_000)
        let setup = try Self.open(data, key: key)
        let records = try setup.validate(bundleID: bundleID, trust: trust, now: Date())
        guard let server = URL(string: setup.anisette) else { throw DriverError.invalidURL }
        let pending = try Reference(key: key, digest: data.sha256().hex)
        let previous = store.read(Reference.self, from: Self.account)
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        var options: Data.WritingOptions = .atomic
        #if os(iOS)
        options.insert(.completeFileProtectionUntilFirstUserAuthentication)
        #endif
        try data.write(to: file(pending), options: options)
        do {
            try repository.updateApps { current in
                for record in records {
                    if let i = current.firstIndex(where: { $0.id == record.id }) {
                        // Re-importing the initial file must not undo a later refresh.
                        if current[i].expiresAt < record.expiresAt { current[i] = record }
                    } else {
                        guard SlotTracker.canInstall(app: record, existingApps: current) == .allowed else {
                            throw RegistrationError.slotLimit
                        }
                        current.append(record)
                    }
                }
                try store.save(pending, as: Self.account)
            }
        } catch {
            if let previous { try store.save(previous, as: Self.account) }
            else { store.delete(account: Self.account) }
            if previous?.digest != pending.digest { try? FileManager.default.removeItem(at: file(pending)) }
            throw error
        }
        if let previous, previous.digest != pending.digest { try? FileManager.default.removeItem(at: file(previous)) }
        return server
    }
}
