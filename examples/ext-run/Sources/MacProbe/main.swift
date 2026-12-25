import Foundation
import ServiceManagement

// 10.INIX-515: runs inside MacLab.app/Contents/MacOS (sandboxed, as the app): XPC service call, SMAppService login item registration, command-line helper. Prints one JSON record.
setvbuf(stdout, nil, _IOLBF, 0)
var rec: [String: Any] = [:]
let statusName: (SMAppService.Status) -> String = { ["notRegistered", "enabled", "requiresApproval", "notFound"][$0.rawValue] }

// XPC: the embedded service answers reverse().
let conn = NSXPCConnection(serviceName: LabHelperIdentity.xpcService)
conn.remoteObjectInterface = NSXPCInterface(with: LabHelperProtocol.self)
conn.resume()
let sem = DispatchSemaphore(value: 0)
var reply = "", xerr = ""
let proxy = conn.remoteObjectProxyWithErrorHandler { xerr = "\($0)"; sem.signal() } as? LabHelperProtocol
proxy?.reverse("inix-515") { reply = $0; sem.signal() }
if sem.wait(timeout: .now() + 20) == .timedOut { xerr = "no reply in 20 s" }
rec["xpc"] = ["reply": reply, "error": xerr, "service_pid": conn.processIdentifier, "pass": reply == "515-xini"] as [String: Any]
conn.invalidate()

// Login item: register with SMAppService, read the status, look for it in launchctl's per-user list, unregister again.
let svc = SMAppService.loginItem(identifier: LabHelperIdentity.loginItem)
var li: [String: Any] = ["status_before": statusName(svc.status)]
do { try svc.register(); li["register"] = "ok" } catch { li["register"] = "error: \(error)" }
li["status_after"] = statusName(svc.status)
let lc = Process(), pipe = Pipe()
lc.executableURL = URL(fileURLWithPath: "/bin/launchctl"); lc.arguments = ["print-disabled", "gui/\(getuid())"]; lc.standardOutput = pipe
try? lc.run(); lc.waitUntilExit()
li["launchctl_lists_identifier"] = String(decoding: pipe.fileHandleForReading.readDataToEndOfFile(), as: UTF8.self).contains(LabHelperIdentity.loginItem)
do { try svc.unregister(); li["unregister"] = "ok" } catch { li["unregister"] = "error: \(error)" }
li["pass"] = (li["register"] as? String) == "ok" && ["enabled", "requiresApproval"].contains(li["status_after"] as? String ?? "")
rec["login_item"] = li

// Helper: Contents/Helpers/lab-helper inherits this process's sandbox.
var h: [String: Any] = [:]
// Contents/Helpers is not searched by forAuxiliaryExecutable (Contents/MacOS only), so the path is built.
let url = Bundle.main.bundleURL.appendingPathComponent("Contents/Helpers/lab-helper")
if FileManager.default.isExecutableFile(atPath: url.path) {
    let p = Process(), o = Pipe()
    p.executableURL = url; p.arguments = ["hello", "515"]; p.standardOutput = o
    do { try p.run(); p.waitUntilExit(); h["exit"] = p.terminationStatus; h["output"] = String(decoding: o.fileHandleForReading.readDataToEndOfFile(), as: UTF8.self) } catch { h["error"] = "\(error)" }
} else { h["error"] = "lab-helper not found" }
h["pass"] = (h["output"] as? String) == "lab-helper hello 515\n"
rec["helper"] = h
rec["bundle"] = Bundle.main.bundleIdentifier ?? "nil"
print("INIX_EXT_RECORD " + String(decoding: (try? JSONSerialization.data(withJSONObject: rec, options: [.sortedKeys])) ?? Data(), as: UTF8.self))
exit(0)
