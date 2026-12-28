import XCTest

// 2.INIX-186: the smallest UI test that needs the runner app. It drives the target app by bundle id and reaches app.launch().
final class LaunchUITests: XCTestCase {
    @MainActor
    func testLaunchByBundleId() throws {
        // 10.INIX-495: the tvOS, watchOS and macOS runs drive a lab app instead (INIX_TARGET_APP_ID from the .xctestrun); unset it is the UIProbe host as before
        let app = XCUIApplication(bundleIdentifier: ProcessInfo.processInfo.environment["INIX_TARGET_APP_ID"] ?? "uk.co.dynacom.inix.uiprobe")
        app.launch()
        #if INIX_REFERENCE_APP
        // Foreground state can precede a failed scene connection. Query the app itself.
        XCTAssertTrue(app.staticTexts["Ready"].waitForExistence(timeout: executionTimeAllowance))
        #endif
        XCTAssertEqual(app.state, .runningForeground)
        app.terminate()
    }
}
