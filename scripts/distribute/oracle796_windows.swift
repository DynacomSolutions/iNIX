// 10.INIX-796 Mac oracle helper: the Finder windows the window server lists, with no Apple Events (no Automation grant needed).
// One line per Finder window: window: id=N layer=N onscreen=true|false name=<name or ?> bounds=X,Y,W,H, then windows: N finder, M total.
// Run by oracle796.sh:  swiftc -O -o win oracle796_windows.swift && ./win     (or: swift oracle796_windows.swift). Exit 0 even when there is no window.
import Foundation
import CoreGraphics

let list = (CGWindowListCopyWindowInfo([.optionAll], kCGNullWindowID) as? [[String: Any]]) ?? []
var finder = 0
for w in list {
    guard (w[kCGWindowOwnerName as String] as? String) == "Finder" else { continue }
    finder += 1
    let id = (w[kCGWindowNumber as String] as? Int) ?? -1
    let layer = (w[kCGWindowLayer as String] as? Int) ?? -1
    let on = (w[kCGWindowIsOnscreen as String] as? Bool) ?? false
    var name = "?"
    if let n = w[kCGWindowName as String] as? String, !n.isEmpty { name = n }
    var bounds = "?"
    if let d = w[kCGWindowBounds as String] as? [String: Double], let x = d["X"], let y = d["Y"], let bw = d["Width"], let bh = d["Height"] { bounds = "\(Int(x)),\(Int(y)),\(Int(bw)),\(Int(bh))" }
    print("window: id=\(id) layer=\(layer) onscreen=\(on) name=\(name) bounds=\(bounds)")
}
print("windows: \(finder) finder, \(list.count) total")
exit(0)
