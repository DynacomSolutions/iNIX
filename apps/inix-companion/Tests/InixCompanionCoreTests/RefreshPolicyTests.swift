import XCTest
@testable import InixCompanionCore

final class RefreshPolicyTests: XCTestCase {
    private let baseDate = Date(timeIntervalSince1970: 1_700_000_000)

    func testDefaultThresholdSkipsEarlyAndTriggersAt24Hours() {
        let expiresAt = baseDate.addingTimeInterval(RefreshPolicyConstants.freeTeamProfileLifetime)

        let earlyDecision = RefreshPolicy.evaluate(
            expiresAt: expiresAt,
            now: baseDate.addingTimeInterval(5 * 86_400),
            refreshBeforeExpiry: RefreshPolicyConstants.defaultRefreshBeforeExpiry
        )
        XCTAssertEqual(earlyDecision, .skip(remaining: 2 * 86_400))

        let dueDecision = RefreshPolicy.evaluate(
            expiresAt: expiresAt,
            now: baseDate.addingTimeInterval(6 * 86_400),
            refreshBeforeExpiry: RefreshPolicyConstants.defaultRefreshBeforeExpiry
        )
        XCTAssertEqual(dueDecision, .refreshDue(remaining: 86_400))
    }

    func testRefreshOffExpiresAndBlocks() {
        let expiresAt = baseDate.addingTimeInterval(RefreshPolicyConstants.freeTeamProfileLifetime)
        let afterExpiry = expiresAt.addingTimeInterval(120)

        let decision = RefreshPolicy.evaluate(
            expiresAt: expiresAt,
            now: afterExpiry,
            refreshBeforeExpiry: 0
        )
        XCTAssertEqual(decision, .expired(overdue: 120))
    }

    func testLayerAShortCycleThresholdTriggersAtFiveMinutes() {
        let expiresAt = baseDate.addingTimeInterval(RefreshPolicyConstants.freeTeamProfileLifetime)

        let atFourMinutes = RefreshPolicy.evaluate(
            expiresAt: expiresAt,
            now: baseDate.addingTimeInterval(240),
            refreshBeforeExpiry: RefreshPolicyConstants.layerATestRefreshBeforeExpiry
        )
        if case .skip = atFourMinutes {
            // Expected: 4m elapsed leaves 6d 23h 56m remaining.
        } else {
            XCTFail("Expected .skip at T0 + 4m, got \(atFourMinutes)")
        }

        let atFiveMinutes = RefreshPolicy.evaluate(
            expiresAt: expiresAt,
            now: baseDate.addingTimeInterval(300),
            refreshBeforeExpiry: RefreshPolicyConstants.layerATestRefreshBeforeExpiry
        )
        XCTAssertEqual(atFiveMinutes, .refreshDue(remaining: RefreshPolicyConstants.layerATestRefreshBeforeExpiry))
    }

    func testAtomicStateMachineRefusesInstallWithoutSignatureVerification() {
        let originalExpiry = baseDate.addingTimeInterval(3600)
        var machine = RefreshStateMachine(preservedExpiration: originalExpiry)
        machine.beginAnisetteFetch()
        machine.beginProfileRenewal()
        machine.beginResign()
        machine.beginSignatureVerification()

        let allowed = machine.beginInstall()
        XCTAssertFalse(allowed)
        if case let .rolledBack(_, preserved) = machine.state {
            XCTAssertEqual(preserved, originalExpiry)
        } else {
            XCTFail("Expected rolledBack state, got \(machine.state)")
        }
    }

    func testAtomicStateMachineAllowsInstallAfterVerification() {
        let originalExpiry = baseDate.addingTimeInterval(3600)
        let newExpiry = baseDate.addingTimeInterval(RefreshPolicyConstants.freeTeamProfileLifetime)
        var machine = RefreshStateMachine(preservedExpiration: originalExpiry)
        machine.beginAnisetteFetch()
        machine.beginProfileRenewal()
        machine.beginResign()
        machine.beginSignatureVerification()
        machine.markSignatureVerified()

        XCTAssertTrue(machine.beginInstall())
        machine.markSucceeded(newExpiration: newExpiry)
        XCTAssertEqual(machine.state, .succeeded(newExpiration: newExpiry))
    }

    func testSlotTrackerEnforcesThreeActiveAppsAndTenAppIDs() {
        let apps: [ManagedAppRecord] = (1...3).map { index in
            ManagedAppRecord(
                bundleIdentifier: "dev.example.app\(index)",
                displayName: "App \(index)",
                teamIdentifier: "ABCDE12345",
                profileUUID: "uuid-\(index)",
                installedAt: baseDate,
                expiresAt: baseDate.addingTimeInterval(RefreshPolicyConstants.freeTeamProfileLifetime),
                appIDsUsed: ["dev.example.app\(index)"]
            )
        }

        let summary = SlotTracker.summarise(apps: apps)
        XCTAssertEqual(summary.activeAppsUsed, 3)
        XCTAssertEqual(summary.activeAppsRemaining, 0)
        XCTAssertEqual(summary.appIDsUsed, 3)
        XCTAssertFalse(summary.canAddActiveApp)

        let fourthNative = ManagedAppRecord(
            bundleIdentifier: "dev.example.app4",
            displayName: "App 4",
            teamIdentifier: "ABCDE12345",
            profileUUID: "uuid-4",
            installedAt: baseDate,
            expiresAt: baseDate.addingTimeInterval(RefreshPolicyConstants.freeTeamProfileLifetime)
        )
        XCTAssertEqual(
            SlotTracker.canInstall(app: fourthNative, existingApps: apps),
            .deniedAppLimit(used: 4, limit: 3)
        )

        let liveContainerHosted = ManagedAppRecord(
            bundleIdentifier: "dev.example.hosted",
            displayName: "Hosted App",
            teamIdentifier: "ABCDE12345",
            profileUUID: "uuid-hosted",
            installedAt: baseDate,
            expiresAt: baseDate.addingTimeInterval(RefreshPolicyConstants.freeTeamProfileLifetime),
            usesLiveContainer: true
        )
        XCTAssertEqual(
            SlotTracker.canInstall(app: liveContainerHosted, existingApps: apps),
            .allowed
        )

        let appWithManyIDs = ManagedAppRecord(
            bundleIdentifier: "dev.example.app1",
            displayName: "App 1",
            teamIdentifier: "ABCDE12345",
            profileUUID: "uuid-1",
            installedAt: baseDate,
            expiresAt: baseDate.addingTimeInterval(RefreshPolicyConstants.freeTeamProfileLifetime),
            appIDsUsed: (1...9).map { "dev.example.ext\($0)" }
        )
        XCTAssertEqual(
            SlotTracker.canInstall(app: appWithManyIDs, existingApps: apps),
            .deniedAppIDLimit(used: 11, limit: 10)
        )
    }

    func testFailureNotificationSchedulesBeforeDaySixAndAlertsImmediatelyInsideWindow() {
        let expiresAt = baseDate.addingTimeInterval(RefreshPolicyConstants.freeTeamProfileLifetime)

        let earlyFailure = RefreshPolicy.notificationForRefreshFailure(
            appName: "Probe",
            bundleIdentifier: "dev.example.probe",
            expiresAt: expiresAt,
            now: baseDate.addingTimeInterval(2 * 86_400),
            errorMessage: "Anisette timeout"
        )
        if case let .scheduleExpiryWarning(fireAt, _, _) = earlyFailure {
            XCTAssertEqual(fireAt, expiresAt.addingTimeInterval(-RefreshPolicyConstants.defaultFailureAlertThreshold))
        } else {
            XCTFail("Expected scheduled warning, got \(earlyFailure)")
        }

        let urgentFailure = RefreshPolicy.notificationForRefreshFailure(
            appName: "Probe",
            bundleIdentifier: "dev.example.probe",
            expiresAt: expiresAt,
            now: baseDate.addingTimeInterval(6 * 86_400 + 600),
            errorMessage: "Anisette unreachable"
        )
        if case .sendImmediateFailureAlert = urgentFailure {
            // Expected immediate alert inside the 24h window.
        } else {
            XCTFail("Expected immediate failure alert, got \(urgentFailure)")
        }
    }

    func testAnisetteURLValidation() {
        XCTAssertTrue(RefreshConfiguration.validateAnisetteURL(URL(string: "https://anisette.example.com")!))
        XCTAssertTrue(RefreshConfiguration.validateAnisetteURL(URL(string: "http://127.0.0.1:6969")!))
        XCTAssertTrue(RefreshConfiguration.validateAnisetteURL(URL(string: "http://localhost:6969")!))
        XCTAssertFalse(RefreshConfiguration.validateAnisetteURL(URL(string: "https://anisette.example.invalid")!))
        XCTAssertFalse(RefreshConfiguration.validateAnisetteURL(URL(string: "https://user:pass@anisette.example.com")!))
        XCTAssertFalse(RefreshConfiguration.validateAnisetteURL(URL(string: "http://remote.example.com")!))
        XCTAssertFalse(RefreshConfiguration.validateAnisetteURL(URL(string: "ftp://anisette.example.com")!))

        let redacted = RefreshConfiguration.redactedURLDescription("https://user:secret@anisette.example.com/a?token=123#frag")
        XCTAssertFalse(redacted.contains("secret"))
        XCTAssertFalse(redacted.contains("token=123"))
        XCTAssertFalse(redacted.contains("frag"))
        XCTAssertTrue(redacted.contains("anisette.example.com"))
    }
}
