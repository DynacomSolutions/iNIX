import SwiftUI

/// One hardware check. It turns green when the tester has done it.
struct CheckRow: View {
    let title: String
    let done: Bool

    var body: some View {
        Label(title, systemImage: done ? "checkmark.circle.fill" : "circle")
            .foregroundStyle(done ? Color.green : Color.secondary)
            .accessibilityValue(done ? "Done" : "Not done")
    }
}
