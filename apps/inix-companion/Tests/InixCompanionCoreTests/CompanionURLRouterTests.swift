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

    func testProbeReportRoundTrip() throws {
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
            dataMarker: "probe-marker-1"
        )

        let url = CompanionURLRouter.url(for: .probeReport(report))
        let parsed = try CompanionURLRouter.parse(url)
        XCTAssertEqual(parsed, .probeReport(report))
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
}
