import AppKit

@main
final class ProgrammaticAppDelegate: NSObject, NSApplicationDelegate {
    var window: NSWindow?
    func applicationDidFinishLaunching(_ notification: Notification) {
        let w = NSWindow(contentViewController: ProbeViewController())
        w.title = "Probe"
        w.makeKeyAndOrderFront(nil)
        window = w
    }
}
