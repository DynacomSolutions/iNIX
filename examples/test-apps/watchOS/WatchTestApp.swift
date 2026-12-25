import SwiftUI
import WatchKit

@main
struct WatchTestApp: App {
    var body: some Scene {
        WindowGroup { ContentView() }
    }
}

/// Checks the touch screen, the Taptic Engine and the Digital Crown.
struct ContentView: View {
    @State private var taps = 0
    @State private var playedHaptic = false
    @State private var crown = 0.0

    var body: some View {
        NavigationStack {
            List {
                Button("Tap me: \(taps)") { taps += 1 }
                Button("Play haptic") {
                    WKInterfaceDevice.current().play(.success)
                    playedHaptic = true
                }
                NavigationLink("Turn the Crown") { CrownView(value: $crown) }
                Section("Checks") {
                    CheckRow(title: "Touch", done: taps > 0)
                    CheckRow(title: "Haptic", done: playedHaptic)
                    CheckRow(title: "Digital Crown", done: crown > 0)
                }
                Section("Device") {
                    Text(WKInterfaceDevice.current().model)
                    Text("watchOS \(WKInterfaceDevice.current().systemVersion)")
                }
            }
            .navigationTitle("iNIX Test")
        }
    }
}

struct CrownView: View {
    @Binding var value: Double

    var body: some View {
        Gauge(value: value, in: 0...100) {
            Text("Crown")
        } currentValueLabel: {
            Text("\(Int(value))")
        }
        .gaugeStyle(.accessoryCircular)
        .scaleEffect(1.6)
        .focusable()
        .digitalCrownRotation($value, from: 0, through: 100, by: 1)
        .navigationTitle("Crown")
    }
}
