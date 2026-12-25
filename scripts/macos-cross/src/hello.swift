import AppKit
import Foundation

let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 320, height: 200),
                      styleMask: [.titled], backing: .buffered, defer: true)
window.title = "iNIX"
print("hello from Swift \(ProcessInfo.processInfo.operatingSystemVersionString)")
