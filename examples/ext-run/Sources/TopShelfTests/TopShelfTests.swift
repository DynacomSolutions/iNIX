import XCTest
@preconcurrency import TVServices

// 10.INIX-515: XCTest against the Linux-built Top Shelf provider. INIX_PROVIDER holds candidate Mach-O paths separated by ':' (first loadable wins).
final class TopShelfTests: XCTestCase {
    func testProviderReturnsSectionedContent() throws {
        var provider: TVTopShelfContentProvider?
        for path in (ProcessInfo.processInfo.environment["INIX_PROVIDER"] ?? "").split(separator: ":") where provider == nil {
            if dlopen(String(path), RTLD_NOW) != nil, let cls = NSClassFromString("TopShelf.ContentProvider") as? TVTopShelfContentProvider.Type {
                provider = cls.init(); print("INIX_EXT_TEST provider loaded from \(path)")
            }
        }
        let p = try XCTUnwrap(provider, "no loadable TopShelf.ContentProvider")
        let done = expectation(description: "content")
        nonisolated(unsafe) var got: TVTopShelfSectionedContent?
        p.loadTopShelfContent { got = $0 as? TVTopShelfSectionedContent; done.fulfill() }
        wait(for: [done], timeout: 20)
        let c = try XCTUnwrap(got)
        XCTAssertEqual(c.sections.count, 1)
        XCTAssertEqual(c.sections[0].title, "Lab")
        XCTAssertEqual(c.sections[0].items.map(\.identifier), ["item-0", "item-1", "item-2"])
        XCTAssertEqual(c.sections[0].items[1].playAction?.url.absoluteString, "inixtvlab://play/1")
    }
}
