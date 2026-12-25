import Foundation

/// Layout direction and locale formatting helpers. Every call takes an explicit locale, so results do not depend on the host.
public enum Direction: String, Sendable { case leftToRight, rightToLeft }

public enum Layout {
    static let rtl: Set<String> = ["ar", "he", "fa", "ur"]

    public static func direction(forLanguage code: String) -> Direction {
        rtl.contains(String(code.prefix(while: { $0 != "-" && $0 != "_" })).lowercased()) ? .rightToLeft : .leftToRight
    }

    /// Leading edge as an x offset inside `width`: the left edge for LTR, the right edge for RTL.
    public static func leadingX(width: Double, direction: Direction) -> Double {
        direction == .leftToRight ? 0 : width
    }

    public static func decimal(_ value: Double, locale: Locale, fractionDigits: Int = 2) -> String {
        let f = NumberFormatter()
        f.locale = locale
        f.numberStyle = .decimal
        f.minimumFractionDigits = fractionDigits
        f.maximumFractionDigits = fractionDigits
        return f.string(from: NSNumber(value: value)) ?? ""
    }

    public static func percent(_ value: Double, locale: Locale) -> String {
        let f = NumberFormatter()
        f.locale = locale
        f.numberStyle = .percent
        return f.string(from: NSNumber(value: value)) ?? ""
    }
}
