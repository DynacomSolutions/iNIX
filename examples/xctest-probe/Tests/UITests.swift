import XCTest

#if INIX_XCUITEST_LIMITS
// The simulator lane links xcuitest787_limits.m for XCTest's snapshot and touch timeouts.
@_silgen_name("xcuitest787_set_request_limits") func setRequestLimits()
#endif

// Set AXSVoiceOverNavigationStyle to Groups before VoiceOver starts. The host has
// one labelled control on iOS. Moving focus must keep VoiceOver inside that app.
final class UITests: XCTestCase {
    @MainActor
    func testVoiceOverNavigationAndAudit() throws {
        guard #available(iOS 27.0, macOS 27.0, tvOS 27.0, watchOS 27.0, visionOS 27.0, *) else {
            throw XCTSkip("XCUIVoiceOverService needs version 27.0 of the OS")
        }
        continueAfterFailure = false
        let app = XCUIApplication(bundleIdentifier: "uk.co.dynacom.inix.uiprobe")
        app.launch()
        #if INIX_XCUITEST_LIMITS
        setRequestLimits()
        #endif

        // launch() returns before the app finishes loading UIKitAccessibility.
        // A query for a real element requires the app's accessibility server.
        #if os(iOS)
        let limit = executionTimeAllowance / 2
        let back = app.buttons["Back"]
        guard back.waitForExistence(timeout: limit) else {
            return XCTFail("The app did not show its Back button within \(limit) s")
        }
        print("INIX506 the app is ready")
        #endif
        let voiceOver = XCUIDevice.shared.voiceOverService
        try voiceOver.enable()
        defer { XCTAssertNoThrow(try voiceOver.disable()) }
        print("INIX506 enable ok")

        #if os(iOS)
        // enable() can return while VoiceOver still reads the home screen. Touch
        // the button once, then observe speech without moving the focus.
        back.tap()
        let start = ProcessInfo.processInfo.systemUptime
        var phrase = ""
        while !phrase.contains("Back button") {
            guard ProcessInfo.processInfo.systemUptime - start < limit else {
                return XCTFail("VoiceOver did not read the Back button within \(limit) s. Last speech: \(phrase)")
            }
            // A stale utterance is a readiness condition. An IPC error is a test failure.
            phrase = try voiceOver.currentSpeech().utterance
            if !phrase.contains("Back button") { Thread.sleep(forTimeInterval: 0.5) }
        }
        print("INIX506 VoiceOver read the element: \(phrase)")
        #endif

        @MainActor func check(_ name: String, _ output: XCUIVoiceOverService.Output) {
            print("INIX506 \(name): \(output)")
            #if os(iOS)
            XCTAssertTrue(output.utterance.contains("Back button"), "\(name) left the app: \(output.utterance)")
            #else
            XCTAssertFalse(output.utterance.isEmpty, "\(name) produced no speech")
            #endif
        }
        check("moveForward", try voiceOver.moveForward())
        check("currentSpeech", try voiceOver.currentSpeech())
        check("moveBackward", try voiceOver.moveBackward())
        #if os(iOS) || os(macOS)
        check("moveIn", try voiceOver.moveIn())
        check("moveOut", try voiceOver.moveOut())
        #endif

        // Audit once, after the server has answered the navigation queries.
        try app.performAccessibilityAudit()
        print("INIX506 audit default ok")
    }
}
