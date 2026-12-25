import XCTest

final class UnitTests: XCTestCase {
    func testArithmetic() {
        XCTAssertEqual(1 + 1, 2)
        XCTAssertNotEqual("a", "b")
    }

    func testExpectation() {
        let done = expectation(description: "done")
        DispatchQueue.main.async { done.fulfill() }
        wait(for: [done], timeout: 5)
    }

    func testThrowing() throws {
        struct Boom: Error {}
        XCTAssertThrowsError(try { throw Boom() }())
    }
}
