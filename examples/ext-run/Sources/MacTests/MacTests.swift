import XCTest

// 10.INIX-515: XCTest against the Linux-built macOS plug-in bundle. INIX_APP is the unpacked MacLab.app.
// shortcut: the XPC service and helper need the app sandbox of their parent, so they are checked by MacProbe, not here.
final class MacTests: XCTestCase {
    func testPlugInLoadsAndAnswers() throws {
        let app = try XCTUnwrap(ProcessInfo.processInfo.environment["INIX_APP"])
        let b = try XCTUnwrap(Bundle(path: app + "/Contents/PlugIns/LabPlugIn.bundle"))
        XCTAssertTrue(b.load())
        let cls = try XCTUnwrap(b.principalClass as? NSObject.Type)
        XCTAssertEqual(cls.init().perform(NSSelectorFromString("title"))?.takeUnretainedValue() as? String, "Lab plug-in")
    }

    func testNestedBundleMetadata() throws {
        let app = try XCTUnwrap(ProcessInfo.processInfo.environment["INIX_APP"])
        for (rel, id) in [("Contents/XPCServices/LabXPCService.xpc", "uk.co.dynacom.inix.macoslab.xpc"), ("Contents/Library/LoginItems/LabLoginItem.app", "uk.co.dynacom.inix.macoslab.loginitem")] {
            let b = try XCTUnwrap(Bundle(path: app + "/" + rel), rel)
            XCTAssertEqual(b.bundleIdentifier, id)
            XCTAssertTrue(FileManager.default.isExecutableFile(atPath: try XCTUnwrap(b.executablePath)))
        }
    }
}
