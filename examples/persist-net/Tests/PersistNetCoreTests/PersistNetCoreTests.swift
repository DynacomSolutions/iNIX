import XCTest
import Foundation
@testable import PersistNetCore

final class FailureTests: XCTestCase {
    func testOfflineAndTimeoutAreDistinct() {
        XCTAssertEqual(classify(urlErrorCode: URLError.notConnectedToInternet.rawValue), .offline)
        XCTAssertEqual(classify(urlErrorCode: URLError.timedOut.rawValue), .timedOut)
        XCTAssertEqual(classify(urlErrorCode: URLError.secureConnectionFailed.rawValue), .tlsRejected)
        XCTAssertEqual(classify(urlErrorCode: -1022), .atsBlocked)  // not a URLError member in corelibs
        XCTAssertEqual(classify(urlErrorCode: 7), .other(7))
    }

    func testDeniedFileWriteMapsToDenied() throws {
        try XCTSkipIf(geteuid() == 0, "root ignores permission bits")
        let dir = FileManager.default.temporaryDirectory.appendingPathComponent("pn-\(UUID().uuidString)")
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        try FileManager.default.setAttributes([.posixPermissions: 0o500], ofItemAtPath: dir.path)
        defer { try? FileManager.default.setAttributes([.posixPermissions: 0o700], ofItemAtPath: dir.path); try? FileManager.default.removeItem(at: dir) }
        XCTAssertThrowsError(try Data("x".utf8).write(to: dir.appendingPathComponent("f"))) { e in
            XCTAssertEqual(classify(cocoaCode: (e as NSError).code), .denied)
        }
    }

    func testMissingFileMapsToMissing() {
        let url = FileManager.default.temporaryDirectory.appendingPathComponent("absent-\(UUID().uuidString)")
        XCTAssertThrowsError(try Data(contentsOf: url)) { e in
            XCTAssertEqual(classify(cocoaCode: (e as NSError).code), .missing)
        }
    }

    func testKeychainStatuses() {
        XCTAssertEqual(classify(osStatus: -34018), .missingEntitlement)
        XCTAssertEqual(classify(osStatus: -25300), .notFound)
        XCTAssertEqual(classify(osStatus: -25299), .duplicate)
        XCTAssertEqual(classify(osStatus: -1), .other(-1))
    }
}

final class MigrationTests: XCTestCase {
    let plan = MigrationPlan(steps: [1: 2, 2: 3])

    func testPathWalksEveryStep() throws { XCTAssertEqual(try plan.path(from: 1, to: 3), [1, 2, 3]) }
    func testSameVersionIsNoop() throws { XCTAssertEqual(try plan.path(from: 2, to: 2), [2]) }
    func testDowngradeRejected() {
        XCTAssertThrowsError(try plan.path(from: 3, to: 1)) { XCTAssertEqual($0 as? MigrationFailure, .downgrade(from: 3, to: 1)) }
    }
    func testGapRejected() {
        XCTAssertThrowsError(try plan.path(from: 1, to: 4)) { XCTAssertEqual($0 as? MigrationFailure, .noPath(from: 1, to: 4)) }
    }
}

final class AtsTests: XCTestCase {
    func testPlainHttpBlockedUnlessExcepted() {
        let http = URL(string: "http://example.test/a")!
        XCTAssertTrue(atsAllows(URL(string: "https://example.test")!, allowsLocalNetworking: false, exceptionDomains: []))
        XCTAssertFalse(atsAllows(http, allowsLocalNetworking: true, exceptionDomains: []))
        XCTAssertTrue(atsAllows(http, allowsLocalNetworking: false, exceptionDomains: ["example.test"]))
    }
    func testLocalNetworkingOnlyWhenEnabled() {
        let u = URL(string: "http://192.168.1.5/x")!
        XCTAssertTrue(atsAllows(u, allowsLocalNetworking: true, exceptionDomains: []))
        XCTAssertFalse(atsAllows(u, allowsLocalNetworking: false, exceptionDomains: []))
        XCTAssertFalse(atsAllows(URL(string: "ftp://localhost/x")!, allowsLocalNetworking: true, exceptionDomains: []))
    }
}

final class DigestTests: XCTestCase {
    func testConstantTimeEqual() {
        XCTAssertTrue(constantTimeEqual("ab12", "ab12"))
        XCTAssertFalse(constantTimeEqual("ab12", "ab13"))
        XCTAssertFalse(constantTimeEqual("ab12", "ab1"))
    }
}
