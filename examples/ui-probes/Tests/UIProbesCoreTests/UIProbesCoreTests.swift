import XCTest
@testable import UIProbesCore

final class PluralTests: XCTestCase {
    func testEnglishOneOther() {
        XCTAssertEqual(Plurals.category(for: 1, language: "en"), .one)
        XCTAssertEqual(Plurals.category(for: 0, language: "en"), .other)
        XCTAssertEqual(Plurals.category(for: 2, language: "en"), .other)
    }
    func testFrenchZeroIsOne() {
        XCTAssertEqual(Plurals.category(for: 0, language: "fr"), .one)
        XCTAssertEqual(Plurals.category(for: 1_000_000, language: "fr"), .many)
        XCTAssertEqual(Plurals.category(for: 5, language: "fr"), .other)
    }
    func testArabicSixForms() {
        let got = [0, 1, 2, 3, 11, 100].map { Plurals.category(for: $0, language: "ar") }
        XCTAssertEqual(got, [.zero, .one, .two, .few, .many, .other])
    }
    func testJapaneseAlwaysOther() {
        XCTAssertEqual(Set((0...30).map { Plurals.category(for: $0, language: "ja") }), [.other])
    }
    func testPickFallsBackToOther() {
        XCTAssertEqual(Plurals.pick([.other: "files"], count: 1, language: "en"), "files")
        XCTAssertEqual(Plurals.pick([.one: "file", .other: "files"], count: 1, language: "en"), "file")
    }
}

final class LayoutTests: XCTestCase {
    func testDirectionFromLanguageTag() {
        XCTAssertEqual(Layout.direction(forLanguage: "ar"), .rightToLeft)
        XCTAssertEqual(Layout.direction(forLanguage: "ar-EG"), .rightToLeft)
        XCTAssertEqual(Layout.direction(forLanguage: "fr_FR"), .leftToRight)
    }
    func testLeadingEdge() {
        XCTAssertEqual(Layout.leadingX(width: 320, direction: .leftToRight), 0)
        XCTAssertEqual(Layout.leadingX(width: 320, direction: .rightToLeft), 320)
    }
    func testDecimalSeparatorFollowsLocale() {
        XCTAssertEqual(Layout.decimal(1.5, locale: Locale(identifier: "en_US")), "1.50")
        XCTAssertEqual(Layout.decimal(1.5, locale: Locale(identifier: "fr_FR")), "1,50")
    }
    func testPercentFollowsLocale() {
        XCTAssertEqual(Layout.percent(0.25, locale: Locale(identifier: "en_US")), "25%")
    }
}
