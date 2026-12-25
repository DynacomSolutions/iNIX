import Foundation
import Network
import os

// Network.framework: TLS and WebSocket connection, path monitor, Bonjour browser (needs NSLocalNetworkUsageDescription and NSBonjourServices), listener.
func runProbe() async {
    let params = NWParameters(tls: NWProtocolTLS.Options(), tcp: NWProtocolTCP.Options())
    params.requiredInterfaceType = .wifi
    params.prohibitExpensivePaths = true
    let ws = NWProtocolWebSocket.Options()
    ws.autoReplyPing = true
    params.defaultProtocolStack.applicationProtocols.insert(ws, at: 0)

    let callbacks = DispatchGroup()
    callbacks.enter() // Connection cancellation.
    callbacks.enter() // Send completion.
    callbacks.enter() // First path update.
    let conn = NWConnection(host: "example.invalid", port: 443, using: params)
    conn.stateUpdateHandler = { state in
        switch state {
        case .waiting(let error): print("offline or denied", error)
        case .failed(let error): print("failed", error)
        case .cancelled: callbacks.leave()
        default: break
        }
    }
    conn.start(queue: DispatchQueue(label: "pn-network.connection"))
    conn.send(content: Data("hello".utf8), completion: .contentProcessed { error in
        print(error as Any)
        callbacks.leave()
    })
    conn.cancel()

    let monitor = NWPathMonitor()
    defer { monitor.cancel() }
    let reportLatency = ProcessInfo.processInfo.environment["INIX_NETWORK_TIMING"] == "1"
    let pathQueue = DispatchQueue(label: "pn-network.path")
    let startTime = OSAllocatedUnfairLock<UInt64?>(initialState: nil)
    monitor.pathUpdateHandler = { path in
        let updated = DispatchTime.now().uptimeNanoseconds
        let started = startTime.withLock { time in
            defer { time = nil }
            return time
        }
        guard let started else { return }
        print(path.status == .satisfied, path.isExpensive, path.usesInterfaceType(.cellular))
        if reportLatency { print("NWPathMonitor update ns: \(updated - started)") }
        callbacks.leave()
    }
    startTime.withLock { $0 = DispatchTime.now().uptimeNanoseconds }
    monitor.start(queue: pathQueue)

    let browser = NWBrowser(for: .bonjour(type: "_inixprobe._tcp", domain: nil), using: .tcp)
    browser.browseResultsChangedHandler = { results, _ in print(results.count) }
    browser.start(queue: .global())
    browser.cancel()

    if let listener = try? NWListener(using: .tcp) {
        listener.service = NWListener.Service(name: "probe", type: "_inixprobe._tcp")
        listener.newConnectionHandler = { $0.cancel() }
        listener.cancel()
    }

    // Keep the process alive for the callbacks. Use one deadline for all three.
    let deadline = DispatchTime.now() + .seconds(2)
    let completed = await withCheckedContinuation { continuation in
        DispatchQueue.global().async {
            continuation.resume(returning: callbacks.wait(timeout: deadline) == .success)
        }
    }
    if !completed {
        monitor.cancel()
        FileHandle.standardError.write(Data("pn-network callbacks timed out\n".utf8))
        exit(EXIT_FAILURE)
    }
}
