import Foundation
import XCTest
@testable import ShareCore

final class CompanionMessageTests: XCTestCase {
    func testDictionaryRoundTripForEveryKind() throws {
        for (i, kind) in CompanionMessage.Kind.allCases.enumerated() {
            let m = try CompanionMessage(kind: kind, id: "m-\(i)", sequence: i, body: "héllo \(kind.rawValue)")
            XCTAssertEqual(try CompanionMessage(dictionary: m.dictionary), m)
        }
    }

    func testDataRoundTripIsStable() throws {
        let m = try CompanionMessage(kind: .state, id: "abc", sequence: 7, body: "{\"x\":1}")
        let data = try m.encoded()
        XCTAssertEqual(try CompanionMessage(data: data), m)
        XCTAssertEqual(String(decoding: data, as: UTF8.self), #"{"body":"{\"x\":1}","id":"abc","kind":"state","seq":7,"v":1}"#)
    }

    func testDictionaryHoldsPropertyListTypesOnly() throws {
        let d = try CompanionMessage(kind: .ping, id: "p", sequence: 0).dictionary
        XCTAssertTrue(d.values.allSatisfy { $0 is String || $0 is Int })
        XCTAssertNoThrow(try PropertyListSerialization.data(fromPropertyList: d, format: .binary, options: 0))
    }

    func testChannelsCoverTheFourPaths() {
        XCTAssertEqual(Set(CompanionChannel.allCases.map(\.rawValue)), ["message", "userInfo", "context", "file"])
    }

    func testRejectsMalformedDictionaries() throws {
        let good = try CompanionMessage(kind: .command, id: "c", sequence: 1, body: "go").dictionary
        func bad(_ label: String, _ edit: (inout [String: Any]) -> Void) {
            var d = good; edit(&d)
            XCTAssertThrowsError(try CompanionMessage(dictionary: d), label) { XCTAssertTrue($0 is ShareError, label) }
        }
        bad("no version") { $0["v"] = nil }
        bad("future version") { $0["v"] = 2 }
        bad("version as string") { $0["v"] = "1" }
        bad("unknown kind") { $0["kind"] = "explode" }
        bad("kind not a string") { $0["kind"] = 3 }
        bad("empty id") { $0["id"] = "" }
        bad("id too long") { $0["id"] = String(repeating: "x", count: 65) }
        bad("negative sequence") { $0["seq"] = -1 }
        bad("sequence as string") { $0["seq"] = "1" }
        bad("body missing") { $0["body"] = nil }
        bad("body too large") { $0["body"] = String(repeating: "y", count: 4097) }
        bad("extra field") { $0["extra"] = 1 }
        bad("body as number") { $0["body"] = 9 }
    }

    func testRejectsMalformedBytes() {
        for text in ["", "not json", "[]", "null", "{", #"{"v":1}"#, #"{"v":1,"kind":"ping","id":"a","seq":0,"body":"","x":null}"#, #"{"v":1,"kind":"ping","id":"a","seq":1.5,"body":""}"#] {
            XCTAssertThrowsError(try CompanionMessage(data: Data(text.utf8)), text)
        }
        XCTAssertThrowsError(try CompanionMessage(data: Data([0xff, 0xfe, 0x00])))
    }
}
