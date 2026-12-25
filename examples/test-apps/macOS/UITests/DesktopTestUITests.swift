import AppKit
import XCTest

/// UI tests that run inside the app. They find each control by its accessibility identifier and send real mouse events
/// through the window server, so the click passes the same path as a click of a user.
///
/// They do not use XCUIApplication: that needs Apple's testmanagerd, which exists only on a Mac.
/// On a Mac, allow the app to post events first: System Settings > Privacy & Security > Accessibility.
@MainActor
final class DesktopTestUITests: XCTestCase {
    private var window: NSWindow!

    override func setUp() async throws {
        try wait("the main window is active") { NSApp.isActive && NSApp.mainWindow?.isKeyWindow == true }
        window = try XCTUnwrap(NSApp.mainWindow)
        try click("reset-button")
    }

    func testTheMenuBarHasEachMenu() throws {
        let titles = try XCTUnwrap(NSApp.mainMenu).items.map(\.title)
        XCTAssertEqual(Array(titles.dropFirst()), ["File", "Edit", "Counter", "Window"])
    }

    func testTheButtonsChangeTheCounter() throws {
        XCTAssertEqual(try text("count-label"), "0")
        try click("increment-button")
        try click("increment-button")
        try click("decrement-button")
        try wait("the counter shows 1") { try self.text("count-label") == "1" }
    }

    func testAClickOnTheSliderChangesTheLevel() throws {
        XCTAssertEqual(try text("level-label"), "50%")
        try click("level-slider", at: 0.95)
        try wait("the level is above 80%") { try self.level > 80 }
    }

    func testTheSwitchKeepsTheWindowOnTop() throws {
        try click("on-top-switch")
        try wait("the window floats") { self.window.level == .floating }
        try click("on-top-switch")
        try wait("the window is normal") { self.window.level == .normal }
    }

    func testAClickBesideTheControlsChangesNothing() throws {
        let content = try XCTUnwrap(window.contentView)
        // The side margin at mid height: a press nearer to the edge starts a window resize.
        try post(at: content.convert(NSPoint(x: 14, y: content.bounds.midY), to: nil))
        pump(until: Date(timeIntervalSinceNow: 0.3)) { false }
        XCTAssertEqual(try text("count-label"), "0")
        XCTAssertEqual(try text("level-label"), "50%")
    }

    func testTheWindowDrawsItsControls() throws {
        let content = try XCTUnwrap(window.contentView)
        let image = try XCTUnwrap(content.bitmapImageRepForCachingDisplay(in: content.bounds))
        content.cacheDisplay(in: content.bounds, to: image)
        let png = try XCTUnwrap(image.representation(using: .png, properties: [:]))
        if let path = ProcessInfo.processInfo.environment["DESKTOP_TEST_SNAPSHOT"] { try png.write(to: URL(fileURLWithPath: path)) }

        let button = try control("increment-button")
        XCTAssertGreaterThan(colours(in: image, of: button.convert(button.bounds, to: content), content), 8, "the button is blank")
        XCTAssertLessThan(colours(in: image, of: NSRect(x: 0, y: 0, width: 12, height: 12), content), 3, "the margin is not empty")
    }

    // MARK: Controls

    private var level: Int { get throws { Int(try text("level-label").dropLast()) ?? -1 } }

    private func text(_ identifier: String) throws -> String {
        try XCTUnwrap(control(identifier) as? NSTextField).stringValue
    }

    private func control(_ identifier: String) throws -> NSView {
        func find(_ view: NSView) -> NSView? {
            view.accessibilityIdentifier() == identifier ? view : view.subviews.lazy.compactMap(find).first
        }
        return try XCTUnwrap(find(XCTUnwrap(window.contentView)), "no control has the identifier \(identifier)")
    }

    // MARK: Events

    /// Click a control in the middle, or at a fraction of its width.
    private func click(_ identifier: String, at fraction: CGFloat = 0.5) throws {
        let view = try control(identifier)
        let area = view.convert(view.bounds, to: nil)
        try post(at: NSPoint(x: area.minX + area.width * fraction, y: area.midY))
    }

    /// Post a mouse press and release at a place in the window, and let the app handle them.
    private func post(at place: NSPoint) throws {
        let screen = window.convertPoint(toScreen: place)
        let top = NSScreen.screens[0].frame.maxY
        for type in [CGEventType.leftMouseDown, .leftMouseUp] {
            let event = CGEvent(mouseEventSource: nil, mouseType: type, mouseCursorPosition: CGPoint(x: screen.x, y: top - screen.y), mouseButton: .left)
            event?.setIntegerValueField(.mouseEventClickState, value: 1)
            event?.post(tap: .cghidEventTap)
        }
        // A control can take the release in its own event loop, so check the last event that the app took.
        var released = false
        pump(until: Date(timeIntervalSinceNow: 20)) { released } handled: { released = NSApp.currentEvent?.type == .leftMouseUp }
        try require(released, "the click at \(screen) did not arrive; on a Mac, allow the app in Privacy & Security > Accessibility")
    }

    private func wait(_ what: String, _ condition: @escaping () throws -> Bool) throws {
        pump(until: Date(timeIntervalSinceNow: 20)) { (try? condition()) == true }
        try require((try? condition()) == true, what)
    }

    /// End this test, and only this one. (`continueAfterFailure = false` ends the whole process when `setUp` is async.)
    private func require(_ ok: Bool, _ message: String) throws {
        _ = try XCTUnwrap(ok ? ok : nil, message)
    }

    private func pump(until end: Date, _ done: () -> Bool, handled: () -> Void = {}) {
        while !done(), end.timeIntervalSinceNow > 0 {
            guard let event = NSApp.nextEvent(matching: .any, until: Date(timeIntervalSinceNow: 0.05), inMode: .default, dequeue: true) else { continue }
            NSApp.sendEvent(event)
            handled()
        }
    }

    /// The number of different colours in a part of the image.
    private func colours(in image: NSBitmapImageRep, of area: NSRect, _ view: NSView) -> Int {
        let scale = CGFloat(image.pixelsWide) / view.bounds.width
        var seen = Set<NSColor>()
        for y in Int(area.minY * scale)..<Int(area.maxY * scale) {
            for x in Int(area.minX * scale)..<Int(area.maxX * scale) {
                if let colour = image.colorAt(x: x, y: view.isFlipped ? y : image.pixelsHigh - 1 - y) { seen.insert(colour) }
            }
        }
        return seen.count
    }
}
