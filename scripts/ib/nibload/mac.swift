// Loads a nib written by scripts/ib/macnib.py in AppKit and prints whether the outlets connected (4.INIX-462).
// Built with -module-name IBFixtures. Usage: mac <MainMenu.nib>
import AppKit

final class AppDelegate: NSObject, NSApplicationDelegate {
    @IBOutlet weak var window: NSWindow!
}

_ = NSApplication.shared
let bytes = try! Data(contentsOf: URL(fileURLWithPath: CommandLine.arguments[1]))
let nib = NSNib(nibData: bytes, bundle: nil)
var top: NSArray?
let ok = nib.instantiate(withOwner: NSApp, topLevelObjects: &top)
let delegate = (top as? [Any])?.compactMap { $0 as? AppDelegate }.first
print("instantiate=\(ok) objects=\(top?.count ?? -1) delegate=\(delegate != nil)")
print("window=\(delegate?.window != nil) title=\(delegate?.window?.title ?? "nil")")
print("mainMenu=\(NSApp.mainMenu?.items.map { $0.title } ?? [])")
exit(ok && delegate?.window != nil ? 0 : 1)
