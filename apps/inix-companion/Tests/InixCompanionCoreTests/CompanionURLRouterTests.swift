import XCTest
@testable import InixCompanionCore

final class CompanionURLRouterTests: XCTestCase {
    func testParsesRefreshAllAndStatusRoutes() throws {
        XCTAssertEqual(try CompanionURLRouter.parse(URL(string: "inix://refresh-all")!), .refreshAll)
        XCTAssertEqual(try CompanionURLRouter.parse(URL(string: "inix://status")!), .status)
    }

    func testParsesRefreshSingleAppRoute() throws {
        let url = URL(string: "inix://refresh?bundleId=dev.dynacom.inix.probe")!
        XCTAssertEqual(try CompanionURLRouter.parse(url), .refresh(bundleIdentifier: "dev.dynacom.inix.probe"))
    }

    func testProbeReportRoundTripMarksUntrustedExternalInput() throws {
        let creation = Date(timeIntervalSince1970: 1_700_000_000)
        let expiration = creation.addingTimeInterval(604_800)
        let recorded = creation.addingTimeInterval(300)
        let report = ProbeStatusReport(
            bundleIdentifier: "dev.dynacom.inix.probe",
            profileUUID: "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
            teamIdentifier: "ABCDE12345",
            creationDate: creation,
            expirationDate: expiration,
            recordedAt: recorded,
            dataMarker: "probe-marker-1",
            untrustedExternalInput: false
        )

        let url = CompanionURLRouter.url(for: .probeReport(report))
        let parsed = try CompanionURLRouter.parse(url)
        var expected = report
        expected = ProbeStatusReport(
            bundleIdentifier: report.bundleIdentifier,
            profileUUID: report.profileUUID,
            teamIdentifier: report.teamIdentifier,
            creationDate: report.creationDate,
            expirationDate: report.expirationDate,
            recordedAt: report.recordedAt,
            dataMarker: report.dataMarker,
            untrustedExternalInput: true
        )
        XCTAssertEqual(parsed, .probeReport(expected))
    }

    func testRejectsInvalidSchemeAndMissingBundleID() {
        XCTAssertThrowsError(try CompanionURLRouter.parse(URL(string: "https://example.invalid/refresh-all")!)) { error in
            XCTAssertEqual(error as? CompanionURLRouterError, .unsupportedScheme("https"))
        }

        XCTAssertThrowsError(try CompanionURLRouter.parse(URL(string: "inix://refresh")!)) { error in
            XCTAssertEqual(error as? CompanionURLRouterError, .missingQueryItem("bundleId"))
        }

        XCTAssertThrowsError(try CompanionURLRouter.parse(URL(string: "inix://unknown-action")!)) { error in
            XCTAssertEqual(error as? CompanionURLRouterError, .unknownHost("unknown-action"))
        }
    }

    func testRejectsInvalidBundleIdentifiers() {
        let invalidIDs = [
            "singlelabel",
            "../evil.bundle",
            "dev.dynacom..double",
            "dev.dynacom.with_underscore",
            "dev.dynacom.with space",
            "dev.dynacom.ctrl\u{0007}id",
            "dev.dynacom.bidi\u{202E}id",
            String(repeating: "a", count: 254) + ".b",
        ]

        for invalid in invalidIDs {
            XCTAssertFalse(CompanionURLRouter.isValidBundleIdentifier(invalid), "Expected invalid: \(invalid.debugDescription)")
        }

        var components = URLComponents()
        components.scheme = "inix"
        components.host = "refresh"
        components.queryItems = [URLQueryItem(name: "bundleId", value: "../evil.bundle")]
        XCTAssertThrowsError(try CompanionURLRouter.parse(components.url!)) { error in
            XCTAssertEqual(error as? CompanionURLRouterError, .invalidBundleIdentifier("../evil.bundle"))
        }

        components.host = "probe-status"
        components.queryItems = [
            URLQueryItem(name: "bundleId", value: "bad_id"),
            URLQueryItem(name: "uuid", value: "u1"),
            URLQueryItem(name: "creation", value: "2026-01-01T00:00:00Z"),
            URLQueryItem(name: "expiration", value: "2026-01-08T00:00:00Z"),
        ]
        XCTAssertThrowsError(try CompanionURLRouter.parse(components.url!)) { error in
            XCTAssertEqual(error as? CompanionURLRouterError, .invalidBundleIdentifier("bad_id"))
        }
    }
}
