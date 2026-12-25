// mo-4zvmmv: the app of the watchOS and visionOS simulator lanes (scripts/darwinuser/watchvision_linux.sh). It fills its window with one colour that no system
// screen uses, so a frame of the device proves that this app is on the screen, and it has a label and a button for the UI test.
import SwiftUI

final class Taps: ObservableObject {
    @Published var count = 0
}

struct ProbeView: View {
    @ObservedObject var taps: Taps

    var body: some View {
        ZStack {
            Color(.sRGB, red: 0, green: 0.6, blue: 0.4, opacity: 1).ignoresSafeArea()
            VStack {
                Text("Taps: \(taps.count)").accessibilityIdentifier("taps")
                Button("Tap") { taps.count += 1 }.accessibilityIdentifier("tap")
            }
        }
    }
}

@main
struct SimProbeApp: App {
    private let taps = Taps()

    var body: some Scene {
        WindowGroup { ProbeView(taps: taps) }
    }
}
