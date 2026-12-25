import AppKit
import SwiftUI

@MainActor
final class AppDelegate: NSObject, NSApplicationDelegate {
    private let mainWindow = MainWindowController()
    private var detailsWindow: NSWindow?

    func applicationWillFinishLaunching(_ notification: Notification) {
        NSApp.mainMenu = makeMainMenu()
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        mainWindow.showWindow(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }

    func applicationSupportsSecureRestorableState(_ app: NSApplication) -> Bool { true }

    /// The details window is SwiftUI, so the app shows that both toolkits draw on this Mac.
    @objc func showDetails(_ sender: Any?) {
        let window = detailsWindow ?? {
            let window = NSWindow(contentViewController: NSHostingController(rootView: DetailsView()))
            window.title = "Details"
            window.styleMask = [.titled, .closable]
            window.isReleasedWhenClosed = false
            window.center()
            detailsWindow = window
            return window
        }()
        window.makeKeyAndOrderFront(sender)
    }

    // MARK: Menu bar

    private func makeMainMenu() -> NSMenu {
        let name = ProcessInfo.processInfo.processName
        let main = NSMenu()

        let app = submenu(name, in: main)
        app.addItem(withTitle: "About \(name)", action: #selector(NSApplication.orderFrontStandardAboutPanel(_:)), keyEquivalent: "")
        item("Show Details", #selector(showDetails(_:)), "i", target: self, in: app)
        app.addItem(.separator())
        app.addItem(withTitle: "Hide \(name)", action: #selector(NSApplication.hide(_:)), keyEquivalent: "h")
        app.addItem(withTitle: "Show All", action: #selector(NSApplication.unhideAllApplications(_:)), keyEquivalent: "")
        app.addItem(.separator())
        app.addItem(withTitle: "Quit \(name)", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")

        let file = submenu("File", in: main)
        file.addItem(withTitle: "Close Window", action: #selector(NSWindow.performClose(_:)), keyEquivalent: "w")

        let edit = submenu("Edit", in: main)
        edit.addItem(withTitle: "Cut", action: #selector(NSText.cut(_:)), keyEquivalent: "x")
        edit.addItem(withTitle: "Copy", action: #selector(NSText.copy(_:)), keyEquivalent: "c")
        edit.addItem(withTitle: "Paste", action: #selector(NSText.paste(_:)), keyEquivalent: "v")
        edit.addItem(withTitle: "Select All", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a")

        let counter = submenu("Counter", in: main)
        item("Increase", #selector(MainWindowController.incrementCount(_:)), "+", target: mainWindow, in: counter)
        item("Decrease", #selector(MainWindowController.decrementCount(_:)), "-", target: mainWindow, in: counter)
        item("Reset", #selector(MainWindowController.resetAll(_:)), "r", target: mainWindow, in: counter)

        let window = submenu("Window", in: main)
        window.addItem(withTitle: "Minimise", action: #selector(NSWindow.performMiniaturize(_:)), keyEquivalent: "m")
        window.addItem(withTitle: "Zoom", action: #selector(NSWindow.performZoom(_:)), keyEquivalent: "")
        NSApp.windowsMenu = window
        return main
    }

    private func submenu(_ title: String, in parent: NSMenu) -> NSMenu {
        let menu = NSMenu(title: title)
        let holder = NSMenuItem(title: title, action: nil, keyEquivalent: "")
        holder.submenu = menu
        parent.addItem(holder)
        return menu
    }

    private func item(_ title: String, _ action: Selector, _ key: String, target: AnyObject, in menu: NSMenu) {
        let item = NSMenuItem(title: title, action: action, keyEquivalent: key)
        item.target = target
        menu.addItem(item)
    }
}
