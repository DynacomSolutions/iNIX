import AppKit

// Resource-backed variant: image and colour come from the compiled bundle.
@main
final class ResourceAppDelegate: NSObject, NSApplicationDelegate {
    var window: NSWindow?
    func applicationDidFinishLaunching(_ notification: Notification) {
        let vc = ProbeViewController()
        vc.title = NSLocalizedString("probe.title", bundle: .main, comment: "")
        _ = NSImage(named: "Image-Scales")
        _ = NSColor(named: "Colour-SRGB")
        let w = NSWindow(contentViewController: vc)
        w.makeKeyAndOrderFront(nil)
        window = w
    }
}
