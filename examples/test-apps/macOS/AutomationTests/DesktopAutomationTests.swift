import XCTest

final class DesktopAutomationTests: XCTestCase {
    @MainActor
    func testCounter() {
        let app = XCUIApplication()
        app.launch()
        defer { app.terminate() }
        XCTAssertEqual(app.state, .runningForeground)
        let count = app.staticTexts["count-label"]
        XCTAssertTrue(count.waitForExistence(timeout: 10))
        XCTAssertEqual(count.value as? String, "0")
        XCTAssertFalse(app.buttons["missing-button"].exists)
        app.buttons["increment-button"].click()
        XCTAssertEqual(count.value as? String, "1")
        app.buttons["Reset"].click()
        XCTAssertEqual(count.value as? String, "0")
    }
}
