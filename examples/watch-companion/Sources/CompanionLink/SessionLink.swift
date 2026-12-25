import Foundation
import ShareCore
import WatchConnectivity

/// WatchConnectivity on both sides of the pair. The same file builds for iOS and watchOS; the iPhone-only members sit behind `#if os(iOS)`.
public final class SessionLink: NSObject, WCSessionDelegate, @unchecked Sendable {
    public var onMessage: (@Sendable (CompanionMessage, CompanionChannel) -> Void)?
    public var onFile: (@Sendable (URL, CompanionMessage) -> Void)?
    public var onError: (@Sendable (Error) -> Void)?
    // The delegate callbacks log with NSLog and the tag INIX-WC, so a run on simulators can show traffic without a screen (8.INIX-424).

    public override init() { super.init() }

    /// False where WatchConnectivity is not supported (iPad); true after activation was requested.
    public func activate() -> Bool {
        guard WCSession.isSupported() else { return false }
        WCSession.default.delegate = self
        WCSession.default.activate()
        return true
    }

    /// Sends over one path. sendMessage needs the counterpart reachable; the other three queue.
    public func send(_ message: CompanionMessage, over channel: CompanionChannel, file: URL? = nil) throws {
        let session = WCSession.default
        NSLog("INIX-WC send channel=%@ id=%@ seq=%d", channel.rawValue, message.id, message.sequence)
        switch channel {
        case .message:
            session.sendMessage(message.dictionary, replyHandler: { [weak self] reply in
                if let m = try? CompanionMessage(dictionary: reply) { self?.onMessage?(m, .message) }
            }, errorHandler: { [weak self] in self?.onError?($0) })
        case .userInfo:
            _ = session.transferUserInfo(message.dictionary)
        case .context:
            try session.updateApplicationContext(message.dictionary)
        case .file:
            guard let file else { throw ShareError.invalidInput("file channel needs a file") }
            _ = session.transferFile(file, metadata: message.dictionary)
        }
    }

    #if os(iOS)
    /// iPhone only: the watch app is paired and installed.
    public var watchReady: Bool { WCSession.default.isPaired && WCSession.default.isWatchAppInstalled }
    #endif

    // MARK: WCSessionDelegate
    public func session(_ session: WCSession, activationDidCompleteWith activationState: WCSessionActivationState, error: Error?) {
        NSLog("INIX-WC activation state=%d reachable=%d error=%@", activationState.rawValue, session.isReachable ? 1 : 0, String(describing: error))
        if let error { onError?(error) }
    }

    public func sessionReachabilityDidChange(_ session: WCSession) { NSLog("INIX-WC reachable=%d", session.isReachable ? 1 : 0) }

    #if os(iOS)
    public func sessionDidBecomeInactive(_ session: WCSession) {}
    public func sessionDidDeactivate(_ session: WCSession) { session.activate() }
    #endif

    public func session(_ session: WCSession, didReceiveMessage message: [String: Any], replyHandler: @escaping ([String: Any]) -> Void) {
        do {
            let m = try CompanionMessage(dictionary: message)
            NSLog("INIX-WC received channel=message id=%@ seq=%d", m.id, m.sequence)
            onMessage?(m, .message)
            replyHandler(try CompanionMessage(kind: .ping, id: m.id, sequence: m.sequence + 1, body: "ack").dictionary)
        } catch { onError?(error); replyHandler([:]) }
    }

    public func session(_ session: WCSession, didReceiveUserInfo userInfo: [String: Any] = [:]) { deliver(userInfo, .userInfo) }
    public func session(_ session: WCSession, didReceiveApplicationContext applicationContext: [String: Any]) { deliver(applicationContext, .context) }

    public func session(_ session: WCSession, didReceive file: WCSessionFile) {
        do { let m = try CompanionMessage(dictionary: file.metadata ?? [:]); NSLog("INIX-WC received channel=file id=%@ seq=%d", m.id, m.sequence); onFile?(file.fileURL, m) } catch { onError?(error) }
    }

    public func session(_ session: WCSession, didFinish userInfoTransfer: WCSessionUserInfoTransfer, error: Error?) { if let error { onError?(error) } }
    public func session(_ session: WCSession, didFinish fileTransfer: WCSessionFileTransfer, error: Error?) { if let error { onError?(error) } }

    private func deliver(_ dict: [String: Any], _ channel: CompanionChannel) {
        do { let m = try CompanionMessage(dictionary: dict); NSLog("INIX-WC received channel=%@ id=%@ seq=%d", channel.rawValue, m.id, m.sequence); onMessage?(m, channel) } catch { onError?(error) }
    }
}
