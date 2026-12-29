import XCTest
@testable import InixCompanionCore
@testable import InixCompanionLive

final class ForcedExpiryRenewalTests: XCTestCase, @unchecked Sendable {
    private let baseDate = Date(timeIntervalSince1970: 1_735_000_000)
    private let validAnisetteURL = URL(string: "https://anisette.example.com")!

    private final class MockRepository: AppStoreRepository, @unchecked Sendable {
        private let lock = NSLock()
        private var storage: [ManagedAppRecord]

        var apps: [ManagedAppRecord] {
            get {
                lock.lock()
                defer { lock.unlock() }
                return storage
            }
            set {
                lock.lock()
                defer { lock.unlock() }
                storage = newValue
            }
        }

        init(apps: [ManagedAppRecord]) {
            self.storage = apps
        }

        func loadApps() -> [ManagedAppRecord] {
            lock.lock()
            defer { lock.unlock() }
            return storage
        }

        func updateApps<T>(_ change: (inout [ManagedAppRecord]) throws -> T) throws -> T {
            lock.lock()
            defer { lock.unlock() }
            return try change(&storage)
        }
    }

    private final class FlakyAnisette: AnisetteClient, @unchecked Sendable {
        private let lock = NSLock()
        private var remainingFailures: Int

        init(failuresBeforeSuccess: Int) {
            self.remainingFailures = failuresBeforeSuccess
        }

        func fetchHeaders(from anisetteURL: URL) async throws -> [String: String] {
            lock.lock()
            let shouldFail = remainingFailures > 0
            if shouldFail {
                remainingFailures -= 1
            }
            lock.unlock()
            if shouldFail {
                throw NSError(
                    domain: "InixForcedExpiryTest",
                    code: 503,
                    userInfo: [NSLocalizedDescriptionKey: "Transient Anisette outage"]
                )
            }
            return ["X-Apple-I-MD": "forced-expiry-md"]
        }
    }

    private struct MockDevServices: DeveloperServicesClient {
        var nextUUID: String
        var lifetime: TimeInterval = RefreshPolicyConstants.freeTeamProfileLifetime

        func renewProfile(
            for app: ManagedAppRecord,
            anisetteHeaders: [String: String],
            now: Date
        ) async throws -> RenewedProfileResult {
            RenewedProfileResult(
                profileUUID: nextUUID,
                teamIdentifier: app.teamIdentifier,
                creationDate: now,
                expirationDate: now.addingTimeInterval(lifetime),
                mobileprovisionData: Data("renewed-plist-\(nextUUID)".utf8)
            )
        }
    }

    private struct MockResigner: AppResigner {
        func resign(app: ManagedAppRecord, profile: RenewedProfileResult) async throws -> SignedArtifact {
            SignedArtifact(
                bundleIdentifier: app.bundleIdentifier,
                teamIdentifier: profile.teamIdentifier,
                profileUUID: profile.profileUUID,
                expirationDate: profile.expirationDate,
                ipaData: Data("resigned-\(profile.profileUUID)".utf8)
            )
        }
    }

    private struct MockVerifier: SignatureVerifier {
        func verify(artifact: SignedArtifact, expectedTeamID: String, expectedBundleID: String) async throws {}
    }

    private final class DataPreservingInstaller: LoopbackInstaller, @unchecked Sendable {
        var dataMarkerByBundle: [String: String]
        let expectedMarkerByBundle: [String: String]
        var mutateMarkerOnInstall = false
        var dropMarkerOnInstall = false
        var installHistory: [SignedArtifact] = []
        var failNextInstall = false
        var deviceStateOnFailure: Bool? = true

        init(dataMarkerByBundle: [String: String]) {
            self.dataMarkerByBundle = dataMarkerByBundle
            self.expectedMarkerByBundle = dataMarkerByBundle
        }

        func installOverLoopback(artifact: SignedArtifact) async throws {
            if failNextInstall {
                failNextInstall = false
                throw NSError(
                    domain: "InixForcedExpiryTest",
                    code: 54,
                    userInfo: [NSLocalizedDescriptionKey: "Loopback lockdown reset"]
                )
            }
            if dropMarkerOnInstall {
                dataMarkerByBundle.removeValue(forKey: artifact.bundleIdentifier)
            } else if mutateMarkerOnInstall {
                dataMarkerByBundle[artifact.bundleIdentifier] = "mutated-marker-\(artifact.profileUUID)"
            }
            guard let expected = expectedMarkerByBundle[artifact.bundleIdentifier],
                  dataMarkerByBundle[artifact.bundleIdentifier] == expected else {
                throw NSError(
                    domain: "InixForcedExpiryTest",
                    code: 70,
                    userInfo: [NSLocalizedDescriptionKey: "dataMarker changed or dropped during renewal"]
                )
            }
            installHistory.append(artifact)
        }

        func verifyDeviceState(bundleIdentifier: String, expectedExpiration: Date) async -> Bool? {
            deviceStateOnFailure
        }
    }

    private final class RecordingNotifier: FailureNotifier, @unchecked Sendable {
        var decisions: [NotificationDecision] = []
        var cancelledBundleIDs: [String] = []

        func notify(decision: NotificationDecision) async {
            decisions.append(decision)
        }

        func cancelNotifications(for bundleIdentifier: String) async {
            cancelledBundleIDs.append(bundleIdentifier)
        }
    }

    private func makeApp(
        bundleID: String = "dev.dynacom.inix.probe",
        displayName: String = "iNIX Probe",
        uuid: String = "uuid-initial-e1",
        expiresAt: Date,
        isCompanion: Bool = false,
        appIDsUsed: [String]? = nil
    ) -> ManagedAppRecord {
        ManagedAppRecord(
            bundleIdentifier: bundleID,
            displayName: displayName,
            teamIdentifier: "TEAM123456",
            profileUUID: uuid,
            installedAt: baseDate,
            expiresAt: expiresAt,
            isCompanion: isCompanion,
            usesLiveContainer: false,
            appIDsUsed: appIDsUsed ?? [bundleID]
        )
    }

    func testApproachingExpiryInsideThresholdTriggersAutomaticRenewal() async throws {
        let initialExpiry = baseDate.addingTimeInterval(RefreshPolicyConstants.defaultRefreshBeforeExpiry - 600)
        let app = makeApp(expiresAt: initialExpiry)
        let repo = MockRepository(apps: [app])
        let installer = DataPreservingInstaller(dataMarkerByBundle: [app.bundleIdentifier: "probe-marker-keep"])
        let notifier = RecordingNotifier()

        let coordinator = LoopbackRefreshCoordinator(
            anisetteClient: FlakyAnisette(failuresBeforeSuccess: 0),
            developerServices: MockDevServices(nextUUID: "uuid-renewed-e2"),
            resigner: MockResigner(),
            verifier: MockVerifier(),
            installer: installer,
            repository: repo,
            notifier: notifier,
            configurationProvider: {
                RefreshConfiguration(
                    refreshBeforeExpiry: RefreshPolicyConstants.defaultRefreshBeforeExpiry,
                    anisetteURL: self.validAnisetteURL
                )
            },
            pairingFileAvailable: { true },
            clock: { self.baseDate },
            flightRegistry: RefreshFlightRegistry()
        )

        let result = try await coordinator.refresh(bundleIdentifier: app.bundleIdentifier, force: false)
        XCTAssertFalse(result.skipped)
        XCTAssertFalse(result.rolledBack)
        XCTAssertEqual(result.profileUUID, "uuid-renewed-e2")
        XCTAssertGreaterThan(result.resultingExpiration, initialExpiry)
        XCTAssertEqual(installer.installHistory.count, 1)
        XCTAssertEqual(installer.dataMarkerByBundle[app.bundleIdentifier], "probe-marker-keep")
        XCTAssertEqual(repo.apps.first?.profileUUID, "uuid-renewed-e2")
    }

    func testAlreadyExpiredProfileAndForcedExpiryOverrideReinstallAndPreserveMarker() async throws {
        let expiredAt = baseDate.addingTimeInterval(-3600)
        let freshAt = baseDate.addingTimeInterval(RefreshPolicyConstants.freeTeamProfileLifetime)
        let expiredApp = makeApp(
            bundleID: "dev.dynacom.inix.probe",
            displayName: "iNIX Probe",
            uuid: "uuid-expired-e1",
            expiresAt: expiredAt
        )
        let freshCompanion = makeApp(
            bundleID: "dev.dynacom.inix.companion",
            displayName: "iNIX Companion",
            uuid: "uuid-companion-e1",
            expiresAt: freshAt,
            isCompanion: true
        )
        let repo = MockRepository(apps: [freshCompanion, expiredApp])
        let installer = DataPreservingInstaller(dataMarkerByBundle: [
            expiredApp.bundleIdentifier: "marker-probe-001",
            freshCompanion.bundleIdentifier: "marker-companion-001",
        ])
        let notifier = RecordingNotifier()

        // Using Layer A forced-expiry override (604500s) triggers renewal for both apps after 5 minutes.
        let now = baseDate.addingTimeInterval(300)
        let coordinator = LoopbackRefreshCoordinator(
            anisetteClient: FlakyAnisette(failuresBeforeSuccess: 0),
            developerServices: MockDevServices(nextUUID: "uuid-forced-e2"),
            resigner: MockResigner(),
            verifier: MockVerifier(),
            installer: installer,
            repository: repo,
            notifier: notifier,
            configurationProvider: {
                RefreshConfiguration(
                    refreshBeforeExpiry: RefreshPolicyConstants.layerATestRefreshBeforeExpiry,
                    anisetteURL: self.validAnisetteURL
                )
            },
            pairingFileAvailable: { true },
            clock: { now },
            flightRegistry: RefreshFlightRegistry()
        )

        let results = await coordinator.refreshAll(force: false)
        XCTAssertEqual(results.count, 2)
        // Companion must update last so iOS cannot kill the host mid-batch.
        XCTAssertEqual(results.map(\.bundleIdentifier), [
            "dev.dynacom.inix.probe",
            "dev.dynacom.inix.companion",
        ])
        for result in results {
            XCTAssertFalse(result.skipped)
            XCTAssertFalse(result.rolledBack)
            XCTAssertEqual(result.profileUUID, "uuid-forced-e2")
            XCTAssertGreaterThan(result.resultingExpiration, result.previousExpiration)
        }
        XCTAssertEqual(installer.dataMarkerByBundle[expiredApp.bundleIdentifier], "marker-probe-001")
        XCTAssertEqual(installer.dataMarkerByBundle[freshCompanion.bundleIdentifier], "marker-companion-001")
    }

    func testTransientFailureRollsBackEmitsAlertAndSucceedsOnRetry() async throws {
        let nearExpiry = baseDate.addingTimeInterval(3600)
        let app = makeApp(uuid: "uuid-before-failure", expiresAt: nearExpiry)
        let repo = MockRepository(apps: [app])
        let installer = DataPreservingInstaller(dataMarkerByBundle: [app.bundleIdentifier: "marker-stable"])
        installer.failNextInstall = true
        installer.deviceStateOnFailure = true
        let notifier = RecordingNotifier()
        let anisette = FlakyAnisette(failuresBeforeSuccess: 1)

        let coordinator = LoopbackRefreshCoordinator(
            anisetteClient: anisette,
            developerServices: MockDevServices(nextUUID: "uuid-after-recovery"),
            resigner: MockResigner(),
            verifier: MockVerifier(),
            installer: installer,
            repository: repo,
            notifier: notifier,
            configurationProvider: {
                RefreshConfiguration(
                    refreshBeforeExpiry: RefreshPolicyConstants.layerATestRefreshBeforeExpiry,
                    anisetteURL: self.validAnisetteURL
                )
            },
            pairingFileAvailable: { true },
            clock: { self.baseDate },
            flightRegistry: RefreshFlightRegistry()
        )

        // Attempt 1: transient Anisette outage -> clean rollback + immediate failure alert.
        let first = try await coordinator.refresh(bundleIdentifier: app.bundleIdentifier, force: true)
        XCTAssertTrue(first.rolledBack)
        XCTAssertEqual(first.profileUUID, "uuid-before-failure")
        XCTAssertEqual(first.resultingExpiration, nearExpiry)
        XCTAssertEqual(notifier.decisions.count, 1)
        if case .sendImmediateFailureAlert = notifier.decisions[0] {
            // Expected actionable alert inside failureAlertThreshold.
        } else {
            XCTFail("Expected immediate failure alert on transient outage, got \(notifier.decisions[0])")
        }

        // Attempt 2: loopback lockdown reset -> confirmed rollback + alert.
        let second = try await coordinator.refresh(bundleIdentifier: app.bundleIdentifier, force: true)
        XCTAssertTrue(second.rolledBack)
        XCTAssertEqual(second.resultingExpiration, nearExpiry)
        XCTAssertEqual(repo.apps.first?.lastRollbackVerified, true)
        XCTAssertEqual(notifier.decisions.count, 2)

        // Attempt 3: retry succeeds cleanly, cancels alerts, updates UUID/expiry, preserves marker.
        let third = try await coordinator.refresh(bundleIdentifier: app.bundleIdentifier, force: true)
        XCTAssertFalse(third.rolledBack)
        XCTAssertNil(third.errorMessage)
        XCTAssertEqual(third.profileUUID, "uuid-after-recovery")
        XCTAssertGreaterThan(third.resultingExpiration, nearExpiry)
        XCTAssertEqual(installer.dataMarkerByBundle[app.bundleIdentifier], "marker-stable")
        XCTAssertEqual(notifier.cancelledBundleIDs, [app.bundleIdentifier])
    }

    func testPersonalTeamLimitsRespectedDuringForcedExpiryRenewal() async throws {
        let expiresAt = baseDate.addingTimeInterval(RefreshPolicyConstants.freeTeamProfileLifetime)
        let companion = makeApp(
            bundleID: "dev.dynacom.inix.companion",
            displayName: "iNIX Companion",
            expiresAt: expiresAt,
            isCompanion: true
        )
        let probe = makeApp(
            bundleID: "dev.dynacom.inix.probe",
            displayName: "iNIX Probe",
            expiresAt: expiresAt
        )
        let third = makeApp(
            bundleID: "dev.dynacom.inix.third",
            displayName: "Third App",
            expiresAt: expiresAt
        )
        let tempURL = FileManager.default.temporaryDirectory
            .appendingPathComponent("inix-slot-limit-\(UUID().uuidString).json")
        defer { try? FileManager.default.removeItem(at: tempURL) }
        let fileRepo = FileBackedAppStoreRepository(fileURL: tempURL)
        try fileRepo.register(companion)
        try fileRepo.register(probe)
        try fileRepo.register(third)
        let existing = fileRepo.loadApps()

        // Renewing an existing app in place MUST succeed via LoopbackRefreshCoordinator even at 3/3 active apps.
        XCTAssertEqual(SlotTracker.canInstall(app: probe, existingApps: existing), .allowed)
        let installer = DataPreservingInstaller(dataMarkerByBundle: [probe.bundleIdentifier: "marker-slot-ok"])
        let coordinator = LoopbackRefreshCoordinator(
            anisetteClient: FlakyAnisette(failuresBeforeSuccess: 0),
            developerServices: MockDevServices(nextUUID: "uuid-slot-renewed"),
            resigner: MockResigner(),
            verifier: MockVerifier(),
            installer: installer,
            repository: fileRepo,
            notifier: RecordingNotifier(),
            configurationProvider: {
                RefreshConfiguration(
                    refreshBeforeExpiry: RefreshPolicyConstants.layerATestRefreshBeforeExpiry,
                    anisetteURL: self.validAnisetteURL
                )
            },
            pairingFileAvailable: { true },
            clock: { self.baseDate.addingTimeInterval(300) },
            flightRegistry: RefreshFlightRegistry()
        )
        let renewed = try await coordinator.refresh(bundleIdentifier: probe.bundleIdentifier, force: true)
        XCTAssertFalse(renewed.rolledBack)
        XCTAssertEqual(renewed.profileUUID, "uuid-slot-renewed")

        // Adding a fourth native app during forced-expiry renewal MUST be denied by both SlotTracker and repository.
        let fourth = makeApp(
            bundleID: "dev.dynacom.inix.fourth",
            displayName: "Fourth App",
            expiresAt: expiresAt
        )
        XCTAssertEqual(
            SlotTracker.canInstall(app: fourth, existingApps: fileRepo.loadApps()),
            .deniedAppLimit(used: 4, limit: RefreshPolicyConstants.maxActiveFreeTeamApps)
        )
        XCTAssertThrowsError(try fileRepo.register(fourth)) { error in
            XCTAssertEqual(error as? RegistrationError, .slotLimit)
        }

        // Exceeding the 10-App-ID rolling 7-day ceiling MUST be denied.
        let oversized = makeApp(
            bundleID: "dev.dynacom.inix.probe",
            displayName: "iNIX Probe",
            expiresAt: expiresAt,
            appIDsUsed: (1...9).map { "dev.dynacom.inix.ext\($0)" }
        )
        XCTAssertEqual(
            SlotTracker.canInstall(app: oversized, existingApps: fileRepo.loadApps()),
            .deniedAppIDLimit(used: 11, limit: RefreshPolicyConstants.maxFreeTeamAppIDs)
        )
    }

    func testMutatedOrDroppedDataMarkerFailsRenewalAndRollsBack() async throws {
        let nearExpiry = baseDate.addingTimeInterval(3600)
        for drop in [false, true] {
            let app = makeApp(uuid: "uuid-marker-before", expiresAt: nearExpiry)
            let repo = MockRepository(apps: [app])
            let installer = DataPreservingInstaller(dataMarkerByBundle: [app.bundleIdentifier: "marker-keep"])
            installer.dropMarkerOnInstall = drop
            installer.mutateMarkerOnInstall = !drop
            let notifier = RecordingNotifier()
            let coordinator = LoopbackRefreshCoordinator(
                anisetteClient: FlakyAnisette(failuresBeforeSuccess: 0),
                developerServices: MockDevServices(nextUUID: "uuid-marker-after"),
                resigner: MockResigner(),
                verifier: MockVerifier(),
                installer: installer,
                repository: repo,
                notifier: notifier,
                configurationProvider: {
                    RefreshConfiguration(
                        refreshBeforeExpiry: RefreshPolicyConstants.layerATestRefreshBeforeExpiry,
                        anisetteURL: self.validAnisetteURL
                    )
                },
                pairingFileAvailable: { true },
                clock: { self.baseDate },
                flightRegistry: RefreshFlightRegistry()
            )
            let result = try await coordinator.refresh(bundleIdentifier: app.bundleIdentifier, force: true)
            XCTAssertTrue(result.rolledBack)
            XCTAssertEqual(result.profileUUID, "uuid-marker-before")
            XCTAssertEqual(result.resultingExpiration, nearExpiry)
            XCTAssertTrue(result.errorMessage?.contains("dataMarker") == true)
            XCTAssertEqual(installer.installHistory.count, 0)
        }
    }

    func testProductIconsSurviveCodableRoundTripAndArchive() throws {
        let team = "TEAM123456"
        let bundleID = "dev.dynacom.inix.probe.\(team.lowercased())"
        let pngBytes = Product.pngSignature + Data([0x00, 0x00, 0x00, 0x0D])
        var infoDict: [String: Any] = [
            "CFBundleExecutable": Product.probe,
            "CFBundleIdentifier": bundleID,
            "CFBundlePackageType": "APPL",
            "CFBundleDisplayName": "iNIX Probe",
        ]
        infoDict["CFBundleShortVersionString"] = "1.0"
        let infoData = try PropertyListSerialization.data(fromPropertyList: infoDict, format: .binary, options: 0)
        var executable = Data(count: 32)
        executable.replaceSubrange(0..<4, with: withUnsafeBytes(of: UInt32(0xfeedfacf).littleEndian) { Data($0) })
        executable.replaceSubrange(4..<8, with: withUnsafeBytes(of: UInt32(0x0100000c).littleEndian) { Data($0) })
        executable.replaceSubrange(12..<16, with: withUnsafeBytes(of: UInt32(2).littleEndian) { Data($0) })

        let icons = [
            "AppIcon60x60@2x.png": pngBytes,
            "AppIcon60x60@3x.png": pngBytes + Data([1]),
            "AppIcon76x76@2x~ipad.png": pngBytes + Data([2]),
        ]
        let product = Product(
            name: Product.probe,
            identifier: bundleID,
            appId: "APP123",
            info: infoData,
            executable: executable,
            profile: Data("profile".utf8),
            icons: icons
        )
        try product.validate(team: team)

        let encoded = try PropertyListEncoder().encode(product)
        let decoded = try PropertyListDecoder().decode(Product.self, from: encoded)
        XCTAssertEqual(decoded.icons, icons)
        try decoded.validate(team: team)

        let signed = SignedBundle(executable: executable, resources: Data("resources".utf8))
        let ipaData = try signed.archive(decoded, profile: Data("profile".utf8))
        for (iconName, iconData) in icons {
            let entryPath = Data("Payload/\(Product.probe).app/\(iconName)".utf8)
            XCTAssertNotNil(ipaData.range(of: entryPath), "Missing icon entry \(iconName) in re-signed IPA")
            XCTAssertNotNil(ipaData.range(of: iconData), "Missing icon bytes for \(iconName) in re-signed IPA")
        }
    }

    func testLocalizationParityBetweenEnglishUKAndThai() {
        let enKeys = CompanionLocalizer.allKeys(for: .enGB)
        let thKeys = CompanionLocalizer.allKeys(for: .th)
        XCTAssertEqual(enKeys, thKeys, "en-GB and th localization tables must define identical keys")
        XCTAssertEqual(AppLanguage.resolve(storedValue: "th"), .th)
        XCTAssertEqual(AppLanguage.resolve(storedValue: "en-GB"), .enGB)
        XCTAssertEqual(AppLanguage.resolve(storedValue: nil, preferredLanguages: ["th-TH"]), .th)
        XCTAssertEqual(AppLanguage.resolve(storedValue: nil, preferredLanguages: ["en-US"]), .enGB)
        XCTAssertFalse(CompanionLocalizer.text("status.badge.valid", language: .th).isEmpty)
        XCTAssertNotEqual(
            CompanionLocalizer.text("dashboard.action.refresh_all", language: .enGB),
            CompanionLocalizer.text("dashboard.action.refresh_all", language: .th)
        )
        // Verify failure notifications localise cleanly for both languages.
        let enAlert = RefreshPolicy.notificationForRefreshFailure(
            appName: "iNIX Probe",
            bundleIdentifier: "dev.dynacom.inix.probe",
            expiresAt: baseDate.addingTimeInterval(3600),
            now: baseDate,
            errorMessage: "timeout",
            language: .enGB
        )
        let thAlert = RefreshPolicy.notificationForRefreshFailure(
            appName: "iNIX Probe",
            bundleIdentifier: "dev.dynacom.inix.probe",
            expiresAt: baseDate.addingTimeInterval(3600),
            now: baseDate,
            errorMessage: "timeout",
            language: .th
        )
        XCTAssertNotEqual(enAlert, thAlert)
        XCTAssertNotEqual(
            CompanionLocalizer.formatDate(baseDate, language: .enGB),
            CompanionLocalizer.formatDate(baseDate, language: .th)
        )
    }
}
