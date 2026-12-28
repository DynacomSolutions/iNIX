import XCTest
@testable import InixCompanionCore

final class LoopbackRefreshCoordinatorTests: XCTestCase, @unchecked Sendable {
    private let baseDate = Date(timeIntervalSince1970: 1_700_000_000)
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
        init(apps: [ManagedAppRecord]) { self.storage = apps }
        var removeAfterRead = false
        func loadApps() -> [ManagedAppRecord] {
            lock.lock()
            defer { lock.unlock() }
            defer { if removeAfterRead { storage.removeAll() } }
            return storage
        }
        func updateApps<T>(_ change: (inout [ManagedAppRecord]) throws -> T) throws -> T {
            lock.lock()
            defer { lock.unlock() }
            return try change(&storage)
        }
    }

    private struct MockAnisette: AnisetteClient {
        var error: Error?
        var delayNanoseconds: UInt64 = 0
        func fetchHeaders(from anisetteURL: URL) async throws -> [String: String] {
            if delayNanoseconds > 0 {
                try await Task.sleep(nanoseconds: delayNanoseconds)
            }
            if let error { throw error }
            return ["X-Apple-I-MD": "stub-md"]
        }
    }

    private struct MockDevServices: DeveloperServicesClient {
        var renewedOffset: TimeInterval = 604_800
        var teamIdentifierOverride: String?
        var error: Error?
        func renewProfile(
            for app: ManagedAppRecord,
            anisetteHeaders: [String: String],
            now: Date
        ) async throws -> RenewedProfileResult {
            if let error { throw error }
            return RenewedProfileResult(
                profileUUID: "renewed-uuid",
                teamIdentifier: teamIdentifierOverride ?? app.teamIdentifier,
                creationDate: now,
                expirationDate: now.addingTimeInterval(renewedOffset),
                mobileprovisionData: Data("plist".utf8)
            )
        }
    }

    private struct MockResigner: AppResigner {
        var bundleIDOverride: String?
        var teamIDOverride: String?
        var profileUUIDOverride: String?
        var expirationOverride: Date?
        func resign(app: ManagedAppRecord, profile: RenewedProfileResult) async throws -> SignedArtifact {
            SignedArtifact(
                bundleIdentifier: bundleIDOverride ?? app.bundleIdentifier,
                teamIdentifier: teamIDOverride ?? profile.teamIdentifier,
                profileUUID: profileUUIDOverride ?? profile.profileUUID,
                expirationDate: expirationOverride ?? profile.expirationDate,
                ipaData: Data("signed-ipa".utf8)
            )
        }
    }

    private final class MockVerifier: SignatureVerifier, @unchecked Sendable {
        var shouldFail: Bool
        var lastExpectedTeamID: String?
        var lastExpectedBundleID: String?
        init(shouldFail: Bool = false) {
            self.shouldFail = shouldFail
        }
        func verify(artifact: SignedArtifact, expectedTeamID: String, expectedBundleID: String) async throws {
            lastExpectedTeamID = expectedTeamID
            lastExpectedBundleID = expectedBundleID
            if shouldFail {
                throw CoordinatorError.signatureVerificationFailed("Invalid code signature")
            }
        }
    }

    private final class MockInstaller: LoopbackInstaller, @unchecked Sendable {
        var installCallCount = 0
        var error: Error?
        var deviceStateResult: Bool? = nil
        func installOverLoopback(artifact: SignedArtifact) async throws {
            installCallCount += 1
            if let error { throw error }
        }
        func verifyDeviceState(bundleIdentifier: String, expectedExpiration: Date) async -> Bool? {
            deviceStateResult
        }
    }

    private final class MockNotifier: FailureNotifier, @unchecked Sendable {
        var decisions: [NotificationDecision] = []
        var cancelledBundleIDs: [String] = []
        func notify(decision: NotificationDecision) async {
            decisions.append(decision)
        }
        func cancelNotifications(for bundleIdentifier: String) async {
            cancelledBundleIDs.append(bundleIdentifier)
        }
    }

    private enum TestFailure: Error {
        case anisetteDown
        case installDropped
    }

    private func makeProbeApp() -> ManagedAppRecord {
        ManagedAppRecord(
            bundleIdentifier: "dev.dynacom.inix.probe",
            displayName: "InixRefreshProbe",
            teamIdentifier: "ABCDE12345",
            profileUUID: "initial-uuid",
            installedAt: baseDate,
            expiresAt: baseDate.addingTimeInterval(RefreshPolicyConstants.freeTeamProfileLifetime)
        )
    }

    func testRemovedRecordIsSkippedEvenWhenForced() async throws {
        let repo = MockRepository(apps: [makeProbeApp()])
        repo.removeAfterRead = true
        let installer = MockInstaller()
        let coordinator = LoopbackRefreshCoordinator(
            anisetteClient: MockAnisette(), developerServices: MockDevServices(),
            resigner: MockResigner(), verifier: MockVerifier(), installer: installer,
            repository: repo, notifier: MockNotifier(),
            configurationProvider: { XCTFail("Started a removed app"); return .defaultConfiguration }
        )
        let results = await coordinator.refreshAll(force: true)
        XCTAssertEqual(results.map(\.skipped), [true])
        XCTAssertEqual(installer.installCallCount, 0)
        XCTAssertTrue(repo.apps.isEmpty)
    }

    func testEarlyFailureDoesNotClearUnverifiedInstall() async throws {
        let app = makeProbeApp()
        let repo = MockRepository(apps: [app])
        let installer = MockInstaller()
        installer.error = TestFailure.installDropped
        for offline in [false, true] {
            let coordinator = LoopbackRefreshCoordinator(
                anisetteClient: MockAnisette(error: offline ? TestFailure.anisetteDown : nil),
                developerServices: MockDevServices(), resigner: MockResigner(),
                verifier: MockVerifier(), installer: installer, repository: repo,
                notifier: MockNotifier(), configurationProvider: {
                    RefreshConfiguration(anisetteURL: self.validAnisetteURL)
                }, clock: { self.baseDate.addingTimeInterval(300) }
            )
            let result = try await coordinator.refresh(bundleIdentifier: app.id, force: true)
            XCTAssertFalse(result.rolledBack)
            guard case .unverifiedRollback = result.state else { return XCTFail("Lost rollback state") }
            XCTAssertEqual(repo.apps.first?.lastRollbackVerified, false)
        }
        XCTAssertEqual(installer.installCallCount, 1)
    }

    func testRegistrationAndBackgroundUpdatesShareATransactionAcrossInstances() async throws {
        let file = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: file) }
        let background = FileBackedAppStoreRepository(fileURL: file)
        let ui = FileBackedAppStoreRepository(fileURL: file)
        let app = makeProbeApp()
        try ui.register(app)
        let companion = ManagedAppRecord(bundleIdentifier: "dev.dynacom.inix.companion",
            displayName: "Companion", teamIdentifier: app.teamIdentifier, profileUUID: "other",
            installedAt: baseDate, expiresAt: app.expiresAt, isCompanion: true)
        try await withThrowingTaskGroup(of: Void.self) { group in
            group.addTask { try ui.register(companion) }
            for _ in 0..<12 {
                group.addTask {
                    try background.updateApps { apps in
                        apps[0].expiresAt.addTimeInterval(1)
                    }
                }
            }
            try await group.waitForAll()
        }
        XCTAssertEqual(ui.loadApps().map(\.id), [app.id, companion.id])
        XCTAssertEqual(background.loadApps().first?.expiresAt, app.expiresAt.addingTimeInterval(12))
        try Data("corrupt".utf8).write(to: file)
        XCTAssertThrowsError(try ui.register(companion))
        XCTAssertEqual(try Data(contentsOf: file), Data("corrupt".utf8))
    }

    func testLayerAShortCycleRenewsExpirationAndPreservesApp() async throws {
        let app = makeProbeApp()
        let repo = MockRepository(apps: [app])
        let verifier = MockVerifier()
        let installer = MockInstaller()
        let notifier = MockNotifier()

        let coordinator = LoopbackRefreshCoordinator(
            anisetteClient: MockAnisette(),
            developerServices: MockDevServices(),
            resigner: MockResigner(),
            verifier: verifier,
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
            clock: { self.baseDate.addingTimeInterval(300) }
        )

        let results = await coordinator.refreshAll()
        XCTAssertEqual(results.count, 1)
        let result = results[0]
        XCTAssertFalse(result.skipped)
        XCTAssertFalse(result.rolledBack)
        XCTAssertGreaterThan(result.resultingExpiration, result.previousExpiration)
        XCTAssertEqual(result.profileUUID, "renewed-uuid")
        XCTAssertEqual(installer.installCallCount, 1)
        XCTAssertEqual(verifier.lastExpectedTeamID, app.teamIdentifier)
        XCTAssertEqual(verifier.lastExpectedBundleID, app.bundleIdentifier)
        XCTAssertTrue(notifier.decisions.isEmpty)
        XCTAssertEqual(notifier.cancelledBundleIDs, [app.bundleIdentifier])
        XCTAssertEqual(repo.apps[0].profileUUID, "renewed-uuid")
    }

    func testTeamIdentifierMismatchInRenewedProfileIsRejected() async throws {
        let app = makeProbeApp()
        let repo = MockRepository(apps: [app])
        let installer = MockInstaller()
        let notifier = MockNotifier()

        let coordinator = LoopbackRefreshCoordinator(
            anisetteClient: MockAnisette(),
            developerServices: MockDevServices(teamIdentifierOverride: "EVILTEAM99"),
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
            clock: { self.baseDate.addingTimeInterval(300) }
        )

        let results = await coordinator.refreshAll()
        XCTAssertEqual(results.count, 1)
        XCTAssertTrue(results[0].rolledBack)
        XCTAssertEqual(installer.installCallCount, 0)
        XCTAssertEqual(repo.apps[0].teamIdentifier, "ABCDE12345")
        XCTAssertTrue(results[0].errorMessage?.contains("Team identifier mismatch") ?? false)
    }

    func testArtifactMetadataMismatchBlocksInstall() async throws {
        let app = makeProbeApp()
        let repo = MockRepository(apps: [app])
        let installer = MockInstaller()
        let notifier = MockNotifier()

        let cases: [MockResigner] = [
            MockResigner(bundleIDOverride: "dev.evil.app"),
            MockResigner(teamIDOverride: "EVILTEAM99"),
            MockResigner(profileUUIDOverride: "wrong-uuid"),
            MockResigner(expirationOverride: baseDate.addingTimeInterval(999_999)),
        ]

        for resigner in cases {
            let coordinator = LoopbackRefreshCoordinator(
                anisetteClient: MockAnisette(),
                developerServices: MockDevServices(),
                resigner: resigner,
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
                clock: { self.baseDate.addingTimeInterval(300) }
            )

            let results = await coordinator.refreshAll()
            XCTAssertTrue(results[0].rolledBack)
            XCTAssertEqual(installer.installCallCount, 0)
            XCTAssertTrue(results[0].errorMessage?.contains("metadata mismatch") ?? false)
        }
    }

    func testInstallerFailureMarksUnverifiedRollbackWhenDeviceStateUnknown() async throws {
        let app = makeProbeApp()
        let repo = MockRepository(apps: [app])
        let installer = MockInstaller()
        installer.error = TestFailure.installDropped
        installer.deviceStateResult = nil
        let notifier = MockNotifier()

        let coordinator = LoopbackRefreshCoordinator(
            anisetteClient: MockAnisette(),
            developerServices: MockDevServices(),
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
            clock: { self.baseDate.addingTimeInterval(300) }
        )

        let results = await coordinator.refreshAll()
        XCTAssertFalse(results[0].rolledBack)
        XCTAssertEqual(repo.apps[0].lastRollbackVerified, false)
        if case .unverifiedRollback = results[0].state {
            // Expected when device state cannot be verified post-install failure.
        } else {
            XCTFail("Expected .unverifiedRollback, got \(results[0].state)")
        }
    }

    func testInstallerFailureMarksRolledBackWhenDeviceStateConfirmedIntact() async throws {
        let app = makeProbeApp()
        let repo = MockRepository(apps: [app])
        let installer = MockInstaller()
        installer.error = TestFailure.installDropped
        installer.deviceStateResult = true
        let notifier = MockNotifier()

        let coordinator = LoopbackRefreshCoordinator(
            anisetteClient: MockAnisette(),
            developerServices: MockDevServices(),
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
            clock: { self.baseDate.addingTimeInterval(300) }
        )

        let results = await coordinator.refreshAll()
        XCTAssertTrue(results[0].rolledBack)
        XCTAssertEqual(repo.apps[0].lastRollbackVerified, true)
        if case .rolledBack = results[0].state {
            // Expected when device state is verified intact.
        } else {
            XCTFail("Expected .rolledBack, got \(results[0].state)")
        }
    }

    func testConcurrentRefreshGuardPreventsOverlappingRefreshForSameBundle() async throws {
        let app = makeProbeApp()
        let repo = MockRepository(apps: [app])
        let installer = MockInstaller()
        let notifier = MockNotifier()

        let coordinator = LoopbackRefreshCoordinator(
            anisetteClient: MockAnisette(delayNanoseconds: 200_000_000),
            developerServices: MockDevServices(),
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
            clock: { self.baseDate.addingTimeInterval(300) }
        )

        async let first = coordinator.refresh(bundleIdentifier: app.bundleIdentifier, force: true)
        async let second = coordinator.refresh(bundleIdentifier: app.bundleIdentifier, force: true)
        let r1 = try await first
        let r2 = try await second

        let results = [r1, r2]
        XCTAssertEqual(installer.installCallCount, 1)
        XCTAssertEqual(results.filter { $0.skipped && ($0.errorMessage?.contains("already in progress") ?? false) }.count, 1)
        XCTAssertEqual(results.filter { !$0.skipped && $0.errorMessage == nil }.count, 1)
    }

    func testAnisetteFailureRollsBackAndTriggersNotification() async throws {
        let app = makeProbeApp()
        let repo = MockRepository(apps: [app])
        let installer = MockInstaller()
        let notifier = MockNotifier()

        let coordinator = LoopbackRefreshCoordinator(
            anisetteClient: MockAnisette(error: TestFailure.anisetteDown),
            developerServices: MockDevServices(),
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
            clock: { self.baseDate.addingTimeInterval(6 * 86_400 + 3600) }
        )

        let results = await coordinator.refreshAll()
        XCTAssertEqual(results.count, 1)
        XCTAssertTrue(results[0].rolledBack)
        XCTAssertEqual(results[0].resultingExpiration, app.expiresAt)
        XCTAssertEqual(installer.installCallCount, 0)
        XCTAssertEqual(repo.apps[0].expiresAt, app.expiresAt)
        XCTAssertNotNil(repo.apps[0].lastRefreshError)
        XCTAssertEqual(notifier.decisions.count, 1)
    }

    func testSignatureVerificationFailureNeverCallsInstaller() async throws {
        let app = makeProbeApp()
        let repo = MockRepository(apps: [app])
        let installer = MockInstaller()
        let notifier = MockNotifier()

        let coordinator = LoopbackRefreshCoordinator(
            anisetteClient: MockAnisette(),
            developerServices: MockDevServices(),
            resigner: MockResigner(),
            verifier: MockVerifier(shouldFail: true),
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
            clock: { self.baseDate.addingTimeInterval(300) }
        )

        let results = await coordinator.refreshAll()
        XCTAssertEqual(results.count, 1)
        XCTAssertTrue(results[0].rolledBack)
        XCTAssertEqual(installer.installCallCount, 0)
        XCTAssertEqual(repo.apps[0].profileUUID, "initial-uuid")
        XCTAssertEqual(repo.apps[0].expiresAt, app.expiresAt)
    }

    func testMissingPairingFileFailsCleanlyWithoutInstalling() async throws {
        let app = makeProbeApp()
        let repo = MockRepository(apps: [app])
        let installer = MockInstaller()
        let notifier = MockNotifier()

        let coordinator = LoopbackRefreshCoordinator(
            anisetteClient: MockAnisette(),
            developerServices: MockDevServices(),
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
            pairingFileAvailable: { false },
            clock: { self.baseDate.addingTimeInterval(300) }
        )

        let results = await coordinator.refreshAll()
        XCTAssertTrue(results[0].rolledBack)
        XCTAssertEqual(installer.installCallCount, 0)
        XCTAssertTrue(results[0].errorMessage?.contains("pairing file") ?? false)
    }

    func testPlaceholderAnisetteURLIsRejectedAndRedacted() async throws {
        let app = makeProbeApp()
        let repo = MockRepository(apps: [app])
        let installer = MockInstaller()
        let notifier = MockNotifier()

        let coordinator = LoopbackRefreshCoordinator(
            anisetteClient: MockAnisette(),
            developerServices: MockDevServices(),
            resigner: MockResigner(),
            verifier: MockVerifier(),
            installer: installer,
            repository: repo,
            notifier: notifier,
            configurationProvider: {
                RefreshConfiguration(
                    refreshBeforeExpiry: RefreshPolicyConstants.layerATestRefreshBeforeExpiry,
                    anisetteURL: URL(string: "https://user:secret@anisette.example.invalid/path?token=xyz")!
                )
            },
            pairingFileAvailable: { true },
            clock: { self.baseDate.addingTimeInterval(300) }
        )

        let results = await coordinator.refreshAll()
        XCTAssertTrue(results[0].rolledBack)
        XCTAssertEqual(installer.installCallCount, 0)
        let msg = results[0].errorMessage ?? ""
        XCTAssertFalse(msg.contains("secret"))
        XCTAssertFalse(msg.contains("token=xyz"))
    }

    func testTwoDistinctCoordinatorsShareFlightRegistryAndReleaseSynchronously() async throws {
        let app = makeProbeApp()
        let repo = MockRepository(apps: [app])
        let installer = MockInstaller()
        let notifier = MockNotifier()
        let registry = RefreshFlightRegistry()

        let coordinatorA = LoopbackRefreshCoordinator(
            anisetteClient: MockAnisette(delayNanoseconds: 200_000_000),
            developerServices: MockDevServices(),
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
            clock: { self.baseDate.addingTimeInterval(300) },
            flightRegistry: registry
        )

        let coordinatorB = LoopbackRefreshCoordinator(
            anisetteClient: MockAnisette(delayNanoseconds: 200_000_000),
            developerServices: MockDevServices(),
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
            clock: { self.baseDate.addingTimeInterval(300) },
            flightRegistry: registry
        )

        async let first = coordinatorA.refresh(bundleIdentifier: app.bundleIdentifier, force: true)
        async let second = coordinatorB.refresh(bundleIdentifier: app.bundleIdentifier, force: true)
        let r1 = try await first
        let r2 = try await second

        let concurrent = [r1, r2]
        XCTAssertEqual(installer.installCallCount, 1)
        XCTAssertEqual(
            concurrent.filter { $0.skipped && ($0.errorMessage?.contains("already in progress") ?? false) }.count,
            1
        )
        XCTAssertEqual(concurrent.filter { !$0.skipped && $0.errorMessage == nil }.count, 1)

        // Immediate sequential second refresh with a later clock MUST succeed cleanly
        // (proves the in-flight slot was released synchronously before returning).
        let coordinatorSequential = LoopbackRefreshCoordinator(
            anisetteClient: MockAnisette(),
            developerServices: MockDevServices(),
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
            clock: { self.baseDate.addingTimeInterval(600) },
            flightRegistry: registry
        )

        let sequential = try await coordinatorSequential.refresh(bundleIdentifier: app.bundleIdentifier, force: true)
        XCTAssertFalse(sequential.skipped)
        XCTAssertNil(sequential.errorMessage)
        XCTAssertEqual(installer.installCallCount, 2)
    }
}
