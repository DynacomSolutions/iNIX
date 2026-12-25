import Foundation

/// CLDR plural categories, integer rules only, for the four locales of the probe catalogue.
public enum PluralCategory: String, Sendable, CaseIterable {
    case zero, one, two, few, many, other
}

public enum Plurals {
    /// Category for an integer count. Unknown languages fall back to English rules.
    public static func category(for n: Int, language: String) -> PluralCategory {
        let n = abs(n)
        switch language {
        case "ja": return .other
        case "fr": return n == 0 || n == 1 ? .one : (n != 0 && n % 1_000_000 == 0 ? .many : .other)
        case "ar":
            if n == 0 { return .zero }
            if n == 1 { return .one }
            if n == 2 { return .two }
            if (3...10).contains(n % 100) { return .few }
            if (11...99).contains(n % 100) { return .many }
            return .other
        default: return n == 1 ? .one : .other
        }
    }

    /// Picks the form for `n` from a catalogue-style table; `other` is the required fallback.
    public static func pick(_ forms: [PluralCategory: String], count n: Int, language: String) -> String? {
        forms[category(for: n, language: language)] ?? forms[.other]
    }
}
