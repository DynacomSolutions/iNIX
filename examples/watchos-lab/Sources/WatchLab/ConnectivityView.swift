import SwiftUI
import WatchConnectivity

/// WatchConnectivity activation only; messaging and paired-device delivery belong to 7.INIX-036.
@MainActor
final class Connectivity {
    static let shared = Connectivity()
    private let delegate = ConnectivityDelegate()

    func activate() -> Bool {
        guard WCSession.isSupported() else { return false }
        WCSession.default.delegate = delegate
        WCSession.default.activate()
        return true
    }
}

final class ConnectivityDelegate: NSObject, WCSessionDelegate {
    func session(_ session: WCSession, activationDidCompleteWith activationState: WCSessionActivationState, error: Error?) {}
}

struct ConnectivityView: View {
    @State private var active = false
    var body: some View {
        Button(active ? "Active" : "Activate") { active = Connectivity.shared.activate() }
            .navigationTitle("Connect")
    }
}
