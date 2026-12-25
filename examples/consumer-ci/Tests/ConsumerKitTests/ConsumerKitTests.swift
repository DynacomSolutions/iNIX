// The sample consumer's tests run in the iOS simulator and on macOS through INIX_XCTEST.
import Foundation
import Testing
import XCTest
import ConsumerKit

final class ConsumerKitTests: XCTestCase {
    func testGreetingNamesPlatformUI() {
        // JSONEncoder's key order is not fixed: compare the decoded object
        let got = try? JSONDecoder().decode([String: String].self, from: Data(ConsumerKit.greeting("sim").utf8))
        #if os(macOS)
        let ui = "NSView"
        #else
        let ui = "UIView"
        #endif
        XCTAssertEqual(got, ["name": "sim", "ui": ui])
    }

    func testDeliberateFailure() {
        if ProcessInfo.processInfo.environment["CONSUMER_CI_FAIL"] == "1" { XCTFail("deliberate failure (CONSUMER_CI_FAIL=1)") }
    }
}

@Test func swiftTestingGreeting() {
    #expect(ConsumerKit.greeting("st").contains(#""name":"st""#))
}

@Test func swiftTestingDeliberateFailure() {
    #expect(ProcessInfo.processInfo.environment["CONSUMER_CI_FAIL_ST"] != "1", "deliberate failure (CONSUMER_CI_FAIL_ST=1)")
}
