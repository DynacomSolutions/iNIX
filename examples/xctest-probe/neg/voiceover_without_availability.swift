import XCTest

// Must not compile: voiceOverService is 27.0 API and the deployment target is lower.
final class Bad: XCTestCase {
    @MainActor func testBad() throws {
        try XCUIDevice.shared.voiceOverService.enable()
    }
}
