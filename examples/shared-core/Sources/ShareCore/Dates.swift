import Foundation

/// Date, Calendar, Locale and formatter helpers. Every function takes an explicit
/// locale and time zone so results do not depend on the host (capability: foundation-locale).
public enum DateTools {
    public static func calendar(timeZone: TimeZone) -> Calendar {
        var c = Calendar(identifier: .gregorian)
        c.timeZone = timeZone
        c.locale = Locale(identifier: "en_US_POSIX")
        return c
    }

    /// Formats with an explicit pattern, locale and zone.
    public static func format(_ date: Date, pattern: String, locale: Locale, timeZone: TimeZone) -> String {
        let f = DateFormatter()
        f.locale = locale
        f.timeZone = timeZone
        f.calendar = calendar(timeZone: timeZone)
        f.dateFormat = pattern
        return f.string(from: date)
    }

    /// Adds calendar days; wall-clock time is kept across a DST change.
    public static func adding(days: Int, to date: Date, timeZone: TimeZone) -> Date? {
        calendar(timeZone: timeZone).date(byAdding: .day, value: days, to: date)
    }

    public static func components(of date: Date, timeZone: TimeZone) -> DateComponents {
        calendar(timeZone: timeZone).dateComponents([.year, .month, .day, .hour, .minute, .weekday], from: date)
    }

    /// Decimal with grouping and the locale's separators.
    public static func decimal(_ value: Double, locale: Locale, fractionDigits: Int = 2) -> String {
        let f = NumberFormatter()
        f.locale = locale
        f.numberStyle = .decimal
        f.minimumFractionDigits = fractionDigits
        f.maximumFractionDigits = fractionDigits
        return f.string(from: NSNumber(value: value)) ?? ""
    }

    public static func iso8601(_ date: Date) -> String {
        let f = ISO8601DateFormatter()
        f.formatOptions = [.withInternetDateTime]
        f.timeZone = TimeZone(identifier: "UTC")
        return f.string(from: date)
    }

    public static func parseISO8601(_ text: String) -> Date? {
        let f = ISO8601DateFormatter()
        f.formatOptions = [.withInternetDateTime]
        return f.date(from: text)
    }
}
