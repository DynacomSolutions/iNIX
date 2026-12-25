import XCTest

// mo-4zvmmv: the UI tests of the watchOS and visionOS simulator lanes. The first only launches the app, the second also reads it and presses its button.
final class SimProbeUITests: XCTestCase {
    @MainActor
    private func launched() -> XCUIApplication {
        let app = XCUIApplication(bundleIdentifier: ProcessInfo.processInfo.environment["INIX_TARGET_APP_ID"] ?? "uk.co.dynacom.inix.simprobe")
        app.launch()
        XCTAssertEqual(app.state, .runningForeground)
        return app
    }

    @MainActor
    func testLaunchByBundleId() throws {
        launched().terminate()
    }

    @MainActor
    func testButtonCounts() throws {
        let app = launched()
        let taps = app.staticTexts["taps"]
        XCTAssertTrue(taps.waitForExistence(timeout: 60))
        XCTAssertEqual(taps.label, "Taps: 0")
        app.buttons["tap"].tap()
        XCTAssertTrue(app.staticTexts["Taps: 1"].waitForExistence(timeout: 60))
        app.terminate()
    }
}
