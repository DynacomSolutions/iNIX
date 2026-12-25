import Foundation

/// The state behind the main window. It uses no AppKit, so the unit tests can check it alone.
struct DesktopModel: Equatable {
    static let levels = 0...100

    private(set) var count = 0
    private(set) var level = 50
    var name = ""

    mutating func increment() { count += 1 }

    /// The count never goes below zero.
    mutating func decrement() { count = max(0, count - 1) }

    mutating func setLevel(_ value: Int) {
        level = min(max(value, Self.levels.lowerBound), Self.levels.upperBound)
    }

    mutating func reset() { self = DesktopModel() }

    var greeting: String {
        let trimmed = name.trimmingCharacters(in: .whitespacesAndNewlines)
        return trimmed.isEmpty ? "Type your name above." : "Hello, \(trimmed)."
    }
}
