// 10.INIX-742: app-hosted unit tests of ConsumerHostApp (TEST_HOST, BUNDLE_LOADER), as auralos' AuralOSAgentHostAppTests. Three cases pass inside the
// host app; with CONSUMER_CI_FAIL=1 in the test environment (TEST_RUNNER_CONSUMER_CI_FAIL=1, as with xcodebuild) one fails and xcodebuild (and inix-xcodebuild) exits 65.
import ConsumerKit
import Foundation
import XCTest
@testable import ConsumerHostApp

final class ConsumerHostAppTests: XCTestCase {
    func testGreetingNamesUIKit() {
        let got = try? JSONDecoder().decode([String: String].self, from: Data(ConsumerKit.greeting("hosted").utf8))
        XCTAssertEqual(got, ["name": "hosted", "ui": "UIView"])
    }

    func testRunsInsideTheHostApp() {
        XCTAssertEqual(Bundle.main.bundleIdentifier, "uk.co.dynacom.inix.consumerhostapp")
        XCTAssertEqual(HostMarker.name, "ConsumerHostApp")
        XCTAssertTrue(Bundle.main.bundlePath.hasSuffix("/ConsumerHostApp.app"), Bundle.main.bundlePath)
    }

    func testDeliberateFailure() {
        if ProcessInfo.processInfo.environment["CONSUMER_CI_FAIL"] == "1" { XCTFail("deliberate failure (CONSUMER_CI_FAIL=1)") }
    }
}
