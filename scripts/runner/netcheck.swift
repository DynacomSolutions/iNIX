// 10.INIX-466: what a simulator process sees of the network, one line of JSON-ish text per question. Built on the VM with swiftc for the simulator SDK, run by `simctl spawn`.
import Foundation
import Network
import SystemConfiguration

setvbuf(stdout, nil, _IOLBF, 0)
var ifs: [String] = []
var p: UnsafeMutablePointer<ifaddrs>?
if getifaddrs(&p) == 0 {
    var c = p
    while let a = c {
        let n = String(cString: a.pointee.ifa_name)
        var host = [CChar](repeating: 0, count: 64)
        if let sa = a.pointee.ifa_addr, getnameinfo(sa, socklen_t(sa.pointee.sa_len), &host, 64, nil, 0, NI_NUMERICHOST) == 0 { ifs.append("\(n)=\(String(cString: host)) flags=\(a.pointee.ifa_flags)") }
        c = a.pointee.ifa_next
    }
    freeifaddrs(p)
}
print("getifaddrs", ifs)

var hints = addrinfo(); hints.ai_socktype = SOCK_STREAM
var res: UnsafeMutablePointer<addrinfo>?
let gai = getaddrinfo("example.com", "443", &hints, &res)
print("getaddrinfo example.com", gai, gai == 0 ? "ok" : String(cString: gai_strerror(gai)))

func tcp(_ ip: String) {
    let s = socket(AF_INET, SOCK_STREAM, 0)
    var a = sockaddr_in(); a.sin_len = UInt8(MemoryLayout<sockaddr_in>.size); a.sin_family = sa_family_t(AF_INET); a.sin_port = UInt16(443).bigEndian; inet_pton(AF_INET, ip, &a.sin_addr)
    _ = fcntl(s, F_SETFL, O_NONBLOCK)
    let r = withUnsafePointer(to: &a) { $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { connect(s, $0, socklen_t(MemoryLayout<sockaddr_in>.size)) } }
    var e = errno
    if r != 0 && e == EINPROGRESS {
        var pf = pollfd(fd: s, events: Int16(POLLOUT), revents: 0)
        let n = poll(&pf, 1, 5000)
        var so: Int32 = 0; var l = socklen_t(4); getsockopt(s, SOL_SOCKET, SO_ERROR, &so, &l)
        e = n == 0 ? ETIMEDOUT : so
        print("tcp connect \(ip):443 poll=\(n) errno=\(e) \(String(cString: strerror(e)))")
    } else { print("tcp connect \(ip):443 r=\(r) errno=\(e) \(String(cString: strerror(e)))") }
    close(s)
}
tcp("1.1.1.1"); tcp("93.184.216.34")

var z = sockaddr_in(); z.sin_len = UInt8(MemoryLayout<sockaddr_in>.size); z.sin_family = sa_family_t(AF_INET)
if let r = withUnsafePointer(to: &z, { $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { SCNetworkReachabilityCreateWithAddress(nil, $0) } }) {
    var f = SCNetworkReachabilityFlags(); let ok = SCNetworkReachabilityGetFlags(r, &f)
    print("SCNetworkReachability default-route", ok, "flags", f.rawValue)
}
let q = DispatchQueue(label: "m"); let m = NWPathMonitor(); let sem = DispatchSemaphore(value: 0)
m.pathUpdateHandler = { path in print("NWPath", path.status, "ifaces", path.availableInterfaces.map { $0.name }, "unsatisfied", path.unsatisfiedReason); sem.signal() }
m.start(queue: q); _ = sem.wait(timeout: .now() + 5); m.cancel()

let cfg = URLSessionConfiguration.ephemeral; cfg.timeoutIntervalForRequest = 6
let d = DispatchSemaphore(value: 0)
URLSession(configuration: cfg).dataTask(with: URL(string: "http://example.com/")!) { _, resp, err in
    print("URLSession http://example.com", (resp as? HTTPURLResponse)?.statusCode ?? -1, (err as NSError?).map { "\($0.domain) \($0.code)" } ?? "no error"); d.signal()
}.resume()
if d.wait(timeout: .now() + 10) == .timedOut { print("URLSession no answer in 10 s") }
