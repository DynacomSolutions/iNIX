import WatchConnectivity

// 7.INIX-338: WatchConnectivity (WCSession) on visionOS. Compile and link only: nothing here has run.
// probe: watchconnectivity
final class Session: NSObject, WCSessionDelegate {
    func session(_ session: WCSession, activationDidCompleteWith state: WCSessionActivationState, error: Error?) {}
    func sessionDidBecomeInactive(_ session: WCSession) {}
    func sessionDidDeactivate(_ session: WCSession) {}
}

func runProbe() async {
    guard WCSession.isSupported() else { return }
    let delegate = Session()
    let session = WCSession.default
    session.delegate = delegate
    session.activate()
    try? session.updateApplicationContext(["k": "v"])
    session.transferUserInfo(["k": "v"])
    print(session.activationState.rawValue, session.isReachable, session.isPaired, session.isWatchAppInstalled)
}
