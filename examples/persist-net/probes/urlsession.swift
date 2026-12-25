import Foundation
import Security

// 10.INIX-466: no waitsForConnectivity, so a missing network path returns notConnectedToInternet at once instead of hanging.
// URLSession with ATS (Info.plist NSAppTransportSecurity), TLS floor, background configuration, server-trust delegate, WebSocket task.
final class TrustDelegate: NSObject, URLSessionDelegate, URLSessionTaskDelegate {
    func urlSession(_ session: URLSession, didReceive challenge: URLAuthenticationChallenge) async -> (URLSession.AuthChallengeDisposition, URLCredential?) {
        guard challenge.protectionSpace.authenticationMethod == NSURLAuthenticationMethodServerTrust, let trust = challenge.protectionSpace.serverTrust else {
            return (.performDefaultHandling, nil)
        }
        return SecTrustEvaluateWithError(trust, nil) ? (.useCredential, URLCredential(trust: trust)) : (.cancelAuthenticationChallenge, nil)
    }
}

func runProbe() async {
    let bg = URLSessionConfiguration.background(withIdentifier: "uk.co.dynacom.inix.persistnet.bg")
    bg.sessionSendsLaunchEvents = true
    bg.isDiscretionary = true
    bg.allowsCellularAccess = false

    let cfg = URLSessionConfiguration.ephemeral
    cfg.timeoutIntervalForRequest = 5
    cfg.tlsMinimumSupportedProtocolVersion = .TLSv12
    let session = URLSession(configuration: cfg, delegate: TrustDelegate(), delegateQueue: nil)
    let backgroundSession = URLSession(configuration: bg)
    let upload = backgroundSession.uploadTask(with: URLRequest(url: URL(string: "https://example.invalid/up")!), fromFile: URL(fileURLWithPath: "/dev/null"))
    upload.resume()

    do {
        let (data, response) = try await session.data(from: URL(string: "https://example.invalid/")!)
        print(data.count, (response as? HTTPURLResponse)?.statusCode ?? 0)
    } catch let e as URLError {
        print("url error", e.code.rawValue, e.code == .notConnectedToInternet, e.code == .appTransportSecurityRequiresSecureConnection)
    } catch {
        print(error)
    }

    let ws = session.webSocketTask(with: URL(string: "wss://example.invalid/socket")!)
    ws.resume()
    try? await ws.send(.string("ping"))
    if let message = try? await ws.receive(), case .string(let s) = message { print(s) }
    ws.cancel(with: .goingAway, reason: nil)
}
