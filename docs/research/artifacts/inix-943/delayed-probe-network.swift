import Foundation
import Network
func ts(_ s: String) { var t = timespec(); clock_gettime(CLOCK_MONOTONIC, &t); fputs("T \(t.tv_sec % 1000).\(String(format: "%06d", t.tv_nsec / 1000)) \(s)\n", stderr) }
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
        case .waiting(let error): ts("waiting"); print("offline or denied", error)
        case .failed(let error): print("failed", error)
        default: ts("state \(state)")
        }
    }
    ts("conn.start"); conn.start(queue: .global())
    ts("conn.send"); conn.send(content: Data("hello".utf8), completion: .contentProcessed { error in ts("sent"); print(error as Any) })
    usleep(300_000); ts("conn.cancel"); conn.cancel()
    let monitor = NWPathMonitor()
    monitor.pathUpdateHandler = { path in ts("path"); print(path.status == .satisfied, path.isExpensive, path.usesInterfaceType(.cellular)) }
    ts("mon.start"); monitor.start(queue: .global())
    ts("mon.started"); usleep(300_000); monitor.cancel()
    ts("mon.cancelled")
}
