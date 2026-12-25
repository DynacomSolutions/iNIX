import Foundation

/// Typed error domain for the package (capability: swift-error).
public enum ShareError: Error, Equatable, Sendable {
    case invalidInput(String)
    case notFound(key: String)
    case timedOut
}

extension ShareError: LocalizedError {
    public var errorDescription: String? {
        switch self {
        case .invalidInput(let why): return "invalid input: \(why)"
        case .notFound(let key): return "not found: \(key)"
        case .timedOut: return "timed out"
        }
    }
}

public enum Parsing {
    /// Typed throws: callers see `ShareError` without a cast.
    public static func port(_ text: String) throws(ShareError) -> Int {
        guard let n = Int(text) else { throw .invalidInput("not a number: \(text)") }
        guard (1...65535).contains(n) else { throw .invalidInput("out of range: \(n)") }
        return n
    }

    /// Looks a key up, mapping absence to a typed error.
    public static func value(for key: String, in table: [String: String]) throws(ShareError) -> String {
        guard let v = table[key] else { throw .notFound(key: key) }
        return v
    }

    /// Converts an untyped failure into a Result; rethrown errors keep their identity.
    public static func capture<T>(_ body: () throws -> T) -> Result<T, any Error> {
        Result { try body() }
    }
}
