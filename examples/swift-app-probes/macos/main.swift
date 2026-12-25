import AppKit

final class ProbeAppDelegate: NSObject, NSApplicationDelegate {
    private var window: NSWindow?

    func applicationDidFinishLaunching(_ notification: Notification) {
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 480, height: 240),
                              styleMask: [.titled, .closable, .miniaturizable],
                              backing: .buffered,
                              defer: false)
        let label = NSTextField(labelWithString: "iNIX Linux Swift macOS probe")
        label.frame = NSRect(x: 40, y: 100, width: 400, height: 40)
        label.alignment = .center
        window.contentView?.addSubview(label)
        window.center()
        window.makeKeyAndOrderFront(nil)
        self.window = window
    }
}

let application = NSApplication.shared
let delegate = ProbeAppDelegate()
application.delegate = delegate
application.run()
