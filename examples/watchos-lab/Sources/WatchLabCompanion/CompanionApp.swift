import ShareCore
import SwiftUI
import WatchConnectivity

/// iOS companion that carries the watch app in Watch/ (assembled by scripts/watchos-lab/build.py).
@main
struct WatchLabCompanionApp: App {
    var body: some Scene {
        WindowGroup { CompanionView() }
    }
}

struct CompanionView: View {
    @State private var reachable = false
    var body: some View {
        VStack {
            Text("Watch paired: \(WCSession.isSupported() ? "supported" : "unsupported")")
            Text(DateTools.iso8601(Date(timeIntervalSince1970: 0)))
            Button("Activate") { WCSession.default.activate(); reachable = WCSession.default.isReachable }
        }
    }
}
