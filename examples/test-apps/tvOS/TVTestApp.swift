import SwiftUI
import UIKit

@main
struct TVTestApp: App {
    var body: some Scene {
        WindowGroup { ContentView() }
    }
}

/// Checks the Siri Remote: focus movement, select and play/pause.
struct ContentView: View {
    private static let cards = ["One", "Two", "Three", "Four"]

    @FocusState private var focused: String?
    @State private var movedFocus = false
    @State private var selected: String?
    @State private var pressedPlayPause = false

    var body: some View {
        VStack(spacing: 60) {
            Text("iNIX TV Test").font(.title)
            HStack(spacing: 40) {
                ForEach(Self.cards, id: \.self) { card in
                    Button(card) { selected = card }
                        .focused($focused, equals: card)
                }
            }
            Text(selected.map { "Selected: \($0)" } ?? "Select a button with the remote.")
            HStack(spacing: 60) {
                CheckRow(title: "Move focus", done: movedFocus)
                CheckRow(title: "Select", done: selected != nil)
                CheckRow(title: "Play/Pause", done: pressedPlayPause)
            }
            Text("\(UIDevice.current.model), tvOS \(UIDevice.current.systemVersion)")
                .font(.footnote)
                .foregroundStyle(.secondary)
        }
        .onChange(of: focused) { old, new in
            if let old, let new, old != new { movedFocus = true }
        }
        .onPlayPauseCommand { pressedPlayPause = true }
    }
}
