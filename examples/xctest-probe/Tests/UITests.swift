import XCTest

// XCUIVoiceOverService is API_AVAILABLE(ios, macos, tvos, watchos, visionos 27.0); moveIn and moveOut exist on iOS and macOS only.
// 2.INIX-506: every result is printed as an `INIX506` line (docs/research/inix-506-voiceover-groups.md).
final class UITests: XCTestCase {
    static let id = "uk.co.dynacom.inix.uiprobe"

    // moveIn() and moveOut() need the simulator preference com.apple.VoiceOverTouch AXSVoiceOverNavigationStyle = 1 (Groups; 0 is Flat) before VoiceOver starts.
    // The key was found in the iOS 27.0 simulator runtime: the message "%@() requires VoiceOver Navigation Style to be set to Groups." is in AccessibilityUtilities and the
    // value is AXSettings' voiceOverNavigationStyle. An app cannot set it (the write lands in the app's own preferences, 2.INIX-506), so scripts/xctest/sim_voiceover_groups.sh
    // does it from the host with `simctl spawn defaults write` before the test starts.

    @MainActor
    func testAVoiceOverNavigation() throws {
        guard #available(iOS 27.0, macOS 27.0, tvOS 27.0, watchOS 27.0, visionOS 27.0, *) else { throw XCTSkip("XCUIVoiceOverService needs the 27.0 OS") }
        let app = XCUIApplication(bundleIdentifier: Self.id)
        app.launch()
        let voiceOver = XCUIDevice.shared.voiceOverService
        try voiceOver.enable()
        print("INIX506 enable ok")
        defer { try? voiceOver.disable() }
        func probe<T>(_ name: String, _ body: () throws -> T) -> T? { do { let v = try body(); print("INIX506 \(name): \(v)"); return v } catch { print("INIX506 \(name) failed: \(error)"); return nil } }
        // moveForward right after enable() fails a few times on a fresh boot (2.INIX-490, 2.INIX-500): count the attempts it needs.
        let env = ProcessInfo.processInfo.environment
        let maxAttempts = env["INIX_VO_MAX_ATTEMPTS"].flatMap(Int.init).flatMap { $0 > 0 ? $0 : nil } ?? 8
        let retryInterval = env["INIX_VO_RETRY_INTERVAL"].flatMap(Double.init).flatMap { $0 > 0 ? $0 : nil } ?? 2.0
        var attempts = 0
        var first: XCUIVoiceOverService.Output?
        while first == nil && attempts < maxAttempts {
            attempts += 1
            first = probe("moveForward attempt \(attempts)") { try voiceOver.moveForward() }
            if first == nil { Thread.sleep(forTimeInterval: retryInterval) }
        }
        print("INIX506 moveForward attempts: \(attempts)")
        _ = probe("currentSpeech") { try voiceOver.currentSpeech() }
        _ = probe("moveBackward") { try voiceOver.moveBackward() }
        #if os(iOS) || os(macOS)
        _ = probe("moveIn") { try voiceOver.moveIn() }
        _ = probe("moveOut") { try voiceOver.moveOut() }
        #endif
    }

    @available(iOS 27.0, macOS 27.0, tvOS 27.0, watchOS 27.0, visionOS 27.0, *)
    @MainActor private func forwardAttempts(_ label: String, enableFirst: Bool, settle: TimeInterval) throws {
        let vo = XCUIDevice.shared.voiceOverService
        let app = XCUIApplication(bundleIdentifier: Self.id)
        if enableFirst { try vo.enable() }
        app.launch()
        if !enableFirst { try vo.enable() }
        defer { try? vo.disable() }
        Thread.sleep(forTimeInterval: settle)
        var attempts = 0
        while attempts < 8 { attempts += 1; if (try? vo.moveForward()) != nil { break }; Thread.sleep(forTimeInterval: 2) }
        print("INIX506 variant \(label) moveForward attempts: \(attempts)")
    }

    @MainActor func testVariantSettle8() throws {
        guard #available(iOS 27.0, macOS 27.0, tvOS 27.0, watchOS 27.0, visionOS 27.0, *) else { throw XCTSkip("27.0") }
        try forwardAttempts("settle8", enableFirst: false, settle: 8)
    }

    @MainActor func testVariantEnableFirst() throws {
        guard #available(iOS 27.0, macOS 27.0, tvOS 27.0, watchOS 27.0, visionOS 27.0, *) else { throw XCTSkip("27.0") }
        try forwardAttempts("enableFirst", enableFirst: true, settle: 0)
    }

    // performAccessibilityAudit failed with "Invalid XCUIApplication" for the host without a UIScene life cycle (2.INIX-386, 2.INIX-490); with the UIScene host it passes.
    @MainActor
    func testAuditDefault() {
        let app = XCUIApplication(bundleIdentifier: Self.id)
        app.launch()
        // Under QEMU, UIProbe can take >60 s to finish loading UIKitAccessibility.axbundle and
        // register com.apple.iphone.axserver (after Setting up automation session's 60 s cap),
        // causing an immediate performAccessibilityAudit() to fail with Code=-902 "Invalid target app".
        let env = ProcessInfo.processInfo.environment
        let maxAttempts = env["INIX_AUDIT_MAX_ATTEMPTS"].flatMap(Int.init).flatMap { $0 > 0 ? $0 : nil } ?? 1
        let retryInterval = env["INIX_AUDIT_RETRY_INTERVAL"].flatMap(Double.init).flatMap { $0 > 0 ? $0 : nil } ?? 5.0
        var lastError: Error?
        for attempt in 1...maxAttempts {
            do {
                try app.performAccessibilityAudit()
                print("INIX506 audit default ok")
                return
            } catch {
                lastError = error
                let nsErr = error as NSError
                if nsErr.domain == "com.apple.xcode.xctest.accessibilityAudit" && nsErr.code == -56 && executionTimeAllowance >= 60 {
                    break
                }
                if attempt < maxAttempts {
                    print("INIX506 audit default attempt \(attempt) failed: \(error)")
                    Thread.sleep(forTimeInterval: retryInterval)
                }
            }
        }
        if let lastError {
            print("INIX506 audit default failed: \(lastError)")
        }
    }
}
