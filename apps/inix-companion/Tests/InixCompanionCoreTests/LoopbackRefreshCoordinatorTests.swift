import XCTest
@testable import InixCompanionCore

final class LoopbackRefreshCoordinatorTests: XCTestCase {
    private let baseDate = Date(timeIntervalSince1970: 1_700_000_000)

    private final class MockRepository: AppStoreRepository {
        var apps: [ManagedAppRecord]
        init(apps: [ManagedAppRecord]) { self.apps = apps }
        func loadApps() -> [ManagedAppRecord] { apps }
        func saveApps(_ apps: [ManagedAppRecord]) { self.apps = apps }
    }

    private struct MockAnisette: AnisetteClient {
        var error: Error?
        func fetchHeaders(from anisetteURL: URL) async throws -> [String: String] {
            if let error { throw error }
            return ["X-Apple-I-MD": "stub-md"]
        }
    }

    private struct MockDevServices: DeveloperServicesClient {
        var renewedOffset: TimeInterval = 604_800
        var error: Error?
        func renewProfile(
            for app: ManagedAppRecord,
            anisetteHeaders: [String: String],
            now: Date
        ) async throws -> RenewedProfileResult {
            if let error { throw error }
            return RenewedProfileResult(
                profileUUID: "renewed-uuid",
                teamIdentifier: app.teamIdentifier,
                creationDate: now,
                expirationDate: now.addingTimeInterval(renewedOffset),
                mobileprovisionData: Data("plist".utf8)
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
                ipaData: Data("signed-ipa".utf8)
            )
        }
    }

    private struct MockVerifier: SignatureVerifier {
        var shouldFail = false
        func verify(artifact: SignedArtifact, expectedTeamID: String, expectedBundleID: String) async throws {
            if shouldFail {
                throw CoordinatorError.signatureVerificationFailed("Invalid code signature")
            }
        }
    }

    private final class MockInstaller: LoopbackInstaller, @unchecked Sendable {
        var installCallCount = 0
        func installOverLoopback(artifact: SignedArtifact) async throws {
            installCallCount += 1
        }
    }

    private final class MockNotifier: FailureNotifier, @unchecked Sendable {
        var decisions: [NotificationDecision] = []
        func notify(decision: NotificationDecision) async {
            decisions.append(decision)
        }
    }

    private enum TestFailure: Error {
        case anisetteDown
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

    func testLayerAShortCycleRenewsExpirationAndPreservesApp() async throws {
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
                    anisetteURL: URL(string: "https://anisette.example.invalid")!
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
        XCTAssertTrue(notifier.decisions.isEmpty)
        XCTAssertEqual(repo.apps[0].profileUUID, "renewed-uuid")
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
                    anisetteURL: URL(string: "https://anisette.example.invalid")!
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
                    anisetteURL: URL(string: "https://anisette.example.invalid")!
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
                    anisetteURL: URL(string: "https://anisette.example.invalid")!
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
}
