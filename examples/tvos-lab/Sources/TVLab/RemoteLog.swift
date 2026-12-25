import SwiftUI
import ShareCore

/// Records the last remote events so the views can show them. Main-actor isolated: it is only touched from UI callbacks.
@MainActor @Observable
final class RemoteLog {
    var lines: [String] = []

    func note(_ text: String) {
        lines.append(text)
        if lines.count > 8 { lines.removeFirst() }
    }

    /// ShareCore is linked, not copied.
    var stamp: String { DateTools.iso8601(Date(timeIntervalSince1970: 0)) + " " + FoundationKit.hex(Data([0xCA, 0xFE])) }
}
