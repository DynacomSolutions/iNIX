import Foundation
import Observation
import XCTest
@testable import ShareCore

final class FoundationTests: XCTestCase {
    func testURLBuildingEncodesQuery() {
        let url = FoundationKit.makeURL(host: "example.com", path: "v1/items", query: ["q": "a b&c", "n": "1"])
        XCTAssertEqual(url?.absoluteString, "https://example.com/v1/items?n=1&q=a%20b%26c")
        XCTAssertEqual(url?.host, "example.com")
    }

    func testDataHexRoundTrip() {
        let d = Data([0, 1, 0xab, 0xff])
        XCTAssertEqual(FoundationKit.hex(d), "0001abff")
        XCTAssertEqual(FoundationKit.data(hex: "0001abff"), d)
        XCTAssertNil(FoundationKit.data(hex: "abc"))
        XCTAssertNil(FoundationKit.data(hex: "zz"))
    }

    func testFileRoundTrip() throws {
        let dir = FileManager.default.temporaryDirectory.appendingPathComponent("sharecore-\(UUID().uuidString)")
        defer { try? FileManager.default.removeItem(at: dir) }
        let back = try FoundationKit.fileRoundTrip(Data("héllo".utf8), in: dir, name: "x.bin")
        XCTAssertEqual(String(decoding: back, as: UTF8.self), "héllo")
    }

    func testJSONSerializationKeys() throws {
        let keys = try FoundationKit.topLevelKeys(json: Data(#"{"b":1,"a":[1,2]}"#.utf8))
        XCTAssertEqual(keys, ["a", "b"])
        XCTAssertThrowsError(try FoundationKit.topLevelKeys(json: Data("[1]".utf8)))
    }
}

final class CodableTests: XCTestCase {
    let sample = Booking(
        id: 7, starts: Date(timeIntervalSince1970: 1_800_000_000), status: .confirmed,
        guests: [.init(name: "Ada", age: 36), .init(name: "Bob")], note: nil)

    func testRoundTripPreservesValue() throws {
        XCTAssertEqual(try JSONCoding.roundTrip(sample), sample)
    }

    func testEncodedShapeUsesCustomKeysAndISODate() throws {
        let json = String(decoding: try JSONCoding.encoder().encode(sample), as: UTF8.self)
        XCTAssertEqual(
            json,
            #"{"guests":[{"age":36,"name":"Ada"},{"name":"Bob"}],"id":7,"starts_at":"2027-01-15T08:00:00Z","status":"confirmed"}"#)
    }

    func testDecodeRejectsUnknownEnumAndMissingKey() {
        let bad = Data(#"{"id":1,"starts_at":"2027-01-15T08:00:00Z","status":"bogus","guests":[]}"#.utf8)
        XCTAssertThrowsError(try JSONCoding.decoder().decode(Booking.self, from: bad)) { XCTAssert($0 is DecodingError) }
        XCTAssertThrowsError(try JSONCoding.decoder().decode(Booking.self, from: Data("{}".utf8))) {
            guard case DecodingError.keyNotFound = $0 else { return XCTFail("\($0)") }
        }
    }
}

final class DateLocaleTests: XCTestCase {
    let utc = TimeZone(identifier: "UTC")!
    let london = TimeZone(identifier: "Europe/London")!
    let bangkok = TimeZone(identifier: "Asia/Bangkok")!
    let t = Date(timeIntervalSince1970: 1_800_000_000)  // 2027-01-15T08:00:00Z

    func testFixedPatternAcrossZones() {
        let p = "yyyy-MM-dd HH:mm"
        let posix = Locale(identifier: "en_US_POSIX")
        XCTAssertEqual(DateTools.format(t, pattern: p, locale: posix, timeZone: utc), "2027-01-15 08:00")
        XCTAssertEqual(DateTools.format(t, pattern: p, locale: posix, timeZone: bangkok), "2027-01-15 15:00")
    }

    func testLocaleSpecificNames() {
        XCTAssertEqual(DateTools.format(t, pattern: "EEEE", locale: Locale(identifier: "en_GB"), timeZone: utc), "Friday")
        XCTAssertEqual(DateTools.format(t, pattern: "EEEE", locale: Locale(identifier: "de_DE"), timeZone: utc), "Freitag")
        XCTAssertEqual(DateTools.format(t, pattern: "MMMM", locale: Locale(identifier: "fr_FR"), timeZone: utc), "janvier")
    }

    func testDecimalSeparatorsFollowLocale() {
        XCTAssertEqual(DateTools.decimal(1234567.5, locale: Locale(identifier: "en_US")), "1,234,567.50")
        XCTAssertEqual(DateTools.decimal(1234567.5, locale: Locale(identifier: "de_DE")), "1.234.567,50")
    }

    func testCalendarArithmeticKeepsWallClockAcrossDST() throws {
        // UK clocks go forward on 2027-03-28 at 01:00 UTC.
        let before = DateTools.calendar(timeZone: london).date(from: DateComponents(year: 2027, month: 3, day: 27, hour: 12))!
        let after = try XCTUnwrap(DateTools.adding(days: 1, to: before, timeZone: london))
        XCTAssertEqual(DateTools.components(of: after, timeZone: london).hour, 12)
        XCTAssertEqual(after.timeIntervalSince(before), 23 * 3600)
    }

    func testComponentsAndWeekday() {
        let c = DateTools.components(of: t, timeZone: utc)
        XCTAssertEqual([c.year, c.month, c.day, c.hour, c.weekday], [2027, 1, 15, 8, 6])
    }

    func testISO8601RoundTrip() {
        XCTAssertEqual(DateTools.iso8601(t), "2027-01-15T08:00:00Z")
        XCTAssertEqual(DateTools.parseISO8601("2027-01-15T15:00:00+07:00"), t)
        XCTAssertNil(DateTools.parseISO8601("yesterday"))
    }
}

final class ConcurrencyTests: XCTestCase {
    func testAsyncAwaitTaskGroupKeepsOrder() async {
        let r = await Work.squares(Array(1...20))
        XCTAssertEqual(r, (1...20).map { $0 * $0 })
    }

    func testActorSerialisesConcurrentDeposits() async {
        let ledger = Ledger()
        await withTaskGroup(of: Void.self) { g in
            for _ in 0..<200 { g.addTask { await ledger.deposit(1, to: "a") } }
        }
        let b = await ledger.balance(of: "a")
        XCTAssertEqual(b, 200)
    }

    func testActorThrowsTypedErrorAndKeepsState() async {
        let ledger = Ledger()
        await ledger.deposit(5, to: "a")
        do {
            try await ledger.withdraw(9, from: "a")
            XCTFail("expected throw")
        } catch {
            XCTAssertEqual(error, .invalidInput("insufficient funds: 5 < 9"))
        }
        let b = await ledger.balance(of: "a")
        XCTAssertEqual(b, 5)
    }

    func testCancellationStopsLoop() async {
        let task = Task { try await Work.steps(10_000) }
        try? await Task.sleep(nanoseconds: 30_000_000)
        task.cancel()
        do {
            _ = try await task.value
            XCTFail("expected CancellationError")
        } catch {
            XCTAssertTrue(error is CancellationError)
        }
    }

    func testCancellationHandlerRuns() async {
        let flag = Flag()
        let task = Task { try await Work.observingCancellation({ flag.set() }) { try await Work.steps(10_000) } }
        try? await Task.sleep(nanoseconds: 30_000_000)
        task.cancel()
        _ = try? await task.value
        XCTAssertTrue(flag.isSet)
    }

    func testTimeoutCancelsSlowWork() async {
        do {
            _ = try await Work.withTimeout(nanoseconds: 20_000_000) { try await Work.steps(10_000) }
            XCTFail("expected timeout")
        } catch {
            XCTAssertEqual(error as? ShareError, .timedOut)
        }
        let fast = try? await Work.withTimeout(nanoseconds: 2_000_000_000) { try await Work.steps(2) }
        XCTAssertEqual(fast, 2)
    }
}

final class ErrorTests: XCTestCase {
    func testTypedThrowsIsCatchableWithoutCast() {
        do {
            _ = try Parsing.port("70000")
            XCTFail("expected throw")
        } catch {
            XCTAssertEqual(error, .invalidInput("out of range: 70000"))
        }
        XCTAssertEqual(try? Parsing.port("443"), 443)
    }

    func testNotFoundCarriesKeyAndDescription() {
        XCTAssertThrowsError(try Parsing.value(for: "k", in: [:])) {
            XCTAssertEqual($0 as? ShareError, .notFound(key: "k"))
            XCTAssertEqual($0.localizedDescription, "not found: k")
        }
    }

    func testResultCaptureKeepsError() {
        let r = Parsing.capture { try Parsing.port("x") }
        guard case .failure(let e) = r else { return XCTFail("expected failure") }
        XCTAssertEqual(e as? ShareError, .invalidInput("not a number: x"))
    }
}

final class ObservationTests: XCTestCase {
    func testObservableTracksMutation() {
        let c = Counter()
        let fired = Flag()
        withObservationTracking({ _ = c.count }, onChange: { fired.set() })
        c.increment()
        XCTAssertTrue(fired.isSet)
        XCTAssertEqual(c.count, 1)
    }
}
