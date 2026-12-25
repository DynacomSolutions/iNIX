import AppKit
import SwiftUI
import UniformTypeIdentifiers

/// AppKit side: programmatic NSMenu items, a Dock menu, an NSPanel and the NSDocument open path.
@MainActor
final class LabAppDelegate: NSObject, NSApplicationDelegate, NSMenuItemValidation {
    private var panel: NSPanel?
    private var observer: (any NSObjectProtocol)?

    func applicationDidFinishLaunching(_ notification: Notification) {
        installToolsMenu()
        observer = NotificationCenter.default.addObserver(forName: LabNotification.openTable, object: nil, queue: .main) { [weak self] _ in
            MainActor.assumeIsolated { self?.openTable(nil) }
        }
        // New in 27.0; the lab also builds for a 26.0 deployment target (10.INIX-259).
        if #available(macOS 27.0, *) { NSApp.presentationOptions.insert(.disableScreenCornerInteractions) }
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { false }
    func applicationSupportsSecureRestorableState(_ app: NSApplication) -> Bool { true }

    func applicationDockMenu(_ sender: NSApplication) -> NSMenu? {
        let m = NSMenu()
        m.addItem(withTitle: "Show Panel", action: #selector(showPanel(_:)), keyEquivalent: "")
        return m
    }

    private func installToolsMenu() {
        let tools = NSMenu(title: "Tools")
        let open = tools.addItem(withTitle: "Open Table\u{2026}", action: #selector(openTable(_:)), keyEquivalent: "o")
        open.keyEquivalentModifierMask = [.command, .shift]
        tools.addItem(.separator())
        tools.addItem(withTitle: "Show Panel", action: #selector(showPanel(_:)), keyEquivalent: "p")
        let host = NSMenuItem(title: "Tools", action: nil, keyEquivalent: "")
        host.submenu = tools
        NSApp.mainMenu?.insertItem(host, at: min(3, NSApp.mainMenu?.items.count ?? 0))
    }

    func validateMenuItem(_ item: NSMenuItem) -> Bool {
        item.action == #selector(showPanel(_:)) ? true : item.isEnabled
    }

    @objc func openTable(_ sender: Any?) {
        let open = NSOpenPanel()
        open.allowedContentTypes = [.labTable]
        guard open.runModal() == .OK, let url = open.url else { return }
        do {
            let doc = try TableDocument(contentsOf: url, ofType: UTType.labTable.identifier)
            NSDocumentController.shared.addDocument(doc)
            doc.makeWindowControllers()
            doc.showWindows()
        } catch { NSApp.presentError(error) }
    }

    @objc func showPanel(_ sender: Any?) {
        if panel == nil {
            let p = NSPanel(contentRect: NSRect(x: 0, y: 0, width: 320, height: 200), styleMask: [.titled, .closable, .utilityWindow, .resizable], backing: .buffered, defer: false)
            p.title = "Lab panel"
            p.contentView = NSHostingView(rootView: PanelContent())
            panel = p
        }
        panel?.makeKeyAndOrderFront(nil)
    }
}
