import Foundation
import Network
func ts(_ s: String) { var t = timespec(); clock_gettime(CLOCK_MONOTONIC, &t); fputs("T \(t.tv_sec % 1000).\(String(format: "%06d", t.tv_nsec / 1000)) \(s)\n", stderr) }

// Network.framework: TLS and WebSocket connection, path monitor, Bonjour browser (needs NSLocalNetworkUsageDescription and NSBonjourServices), listener.
func runProbe() async {
    ts("begin")
    let params = NWParameters(tls: NWProtocolTLS.Options(), tcp: NWProtocolTCP.Options())
    params.requiredInterfaceType = .wifi
    params.prohibitExpensivePaths = true
    let ws = NWProtocolWebSocket.Options()
    ws.autoReplyPing = true
    params.defaultProtocolStack.applicationProtocols.insert(ws, at: 0)

    let conn = NWConnection(host: "example.invalid", port: 443, using: params)
    conn.stateUpdateHandler = { state in
        switch state {
        case .waiting(let error): print("offline or denied", error)
        case .failed(let error): print("failed", error)
        default: break
        }
    }
    ts("conn.start"); conn.start(queue: .global()); ts("conn.started")
    conn.send(content: Data("hello".utf8), completion: .contentProcessed { error in print(error as Any) })
    ts("conn.cancel"); conn.cancel()

    let monitor = NWPathMonitor()
    monitor.pathUpdateHandler = { path in ts("path"); print(path.status == .satisfied, path.isExpensive, path.usesInterfaceType(.cellular)) }
    ts("mon.start"); monitor.start(queue: .global()); ts("mon.started")
    monitor.cancel(); ts("mon.cancelled")

    let browser = NWBrowser(for: .bonjour(type: "_inixprobe._tcp", domain: nil), using: .tcp)
    browser.browseResultsChangedHandler = { results, _ in print(results.count) }
    ts("br.start"); browser.start(queue: .global()); browser.cancel(); ts("br.cancelled")

    if let listener = try? NWListener(using: .tcp) {
        listener.service = NWListener.Service(name: "probe", type: "_inixprobe._tcp")
        listener.newConnectionHandler = { $0.cancel() }
        listener.cancel()
    }
    ts("end")
}
