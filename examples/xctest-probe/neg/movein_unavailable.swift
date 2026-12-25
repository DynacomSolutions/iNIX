import XCTest

// Must not compile on tvOS, watchOS or visionOS: moveIn is available on iOS and macOS only.
final class Bad: XCTestCase {
    @MainActor @available(tvOS 27.0, watchOS 27.0, visionOS 27.0, *) func testBad() throws {
        _ = try XCUIDevice.shared.voiceOverService.moveIn()
    }
}
