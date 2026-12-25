import Foundation
import AppKit
import ServiceManagement

/// Client for the embedded XPC service (Contents/XPCServices/LabXPCService.xpc, bundle identifier LabHelperIdentity.xpcService).
enum HelperClient {
    static func reverse(_ text: String) async -> String {
        let connection = NSXPCConnection(serviceName: LabHelperIdentity.xpcService)
        connection.remoteObjectInterface = NSXPCInterface(with: LabHelperProtocol.self)
        connection.resume()
        defer { connection.invalidate() }
        return await withCheckedContinuation { cont in
            let proxy = connection.remoteObjectProxyWithErrorHandler { _ in cont.resume(returning: "xpc error") } as? LabHelperProtocol
            guard let proxy else { cont.resume(returning: "no proxy"); return }
            proxy.reverse(text) { cont.resume(returning: $0) }
        }
    }

    /// The command-line helper in Contents/Helpers. It inherits the sandbox, so Process can start it.
    static func runTool(_ args: [String]) throws -> String {
        guard let url = Bundle.main.url(forAuxiliaryExecutable: "lab-helper") else { return "missing" }
        let p = Process(), pipe = Pipe()
        p.executableURL = url; p.arguments = args; p.standardOutput = pipe
        try p.run(); p.waitUntilExit()
        return String(decoding: pipe.fileHandleForReading.readDataToEndOfFile(), as: UTF8.self)
    }
}

/// The login item helper app in Contents/Library/LoginItems, registered through ServiceManagement.
enum LoginItem {
    static func set(enabled: Bool) -> String {
        let service = SMAppService.loginItem(identifier: LabHelperIdentity.loginItem)
        do {
            if enabled { try service.register() } else { try service.unregister() }
        } catch { return "error: \(error.localizedDescription)" }
        return service.status == .enabled ? "enabled" : "not enabled"
    }
}

/// Plug-in discovery: a loadable bundle in Contents/PlugIns.
enum PlugInLoader {
    static func titles() -> [String] {
        guard let dir = Bundle.main.builtInPlugInsURL,
              let urls = try? FileManager.default.contentsOfDirectory(at: dir, includingPropertiesForKeys: nil) else { return [] }
        return urls.filter { $0.pathExtension == "bundle" }.compactMap { url in
            guard let b = Bundle(url: url), b.load(), let cls = b.principalClass as? NSObject.Type else { return nil }
            return cls.init().perform(NSSelectorFromString("title"))?.takeUnretainedValue() as? String
        }
    }
}

/// Loads the compiled MainMenu.nib (from Resources/MainMenu.xib) on demand; it is not the application's main nib, because SwiftUI owns the menu bar.
@MainActor
enum NibLoader {
    static func loadMenuObjects() -> [Any] {
        var top: NSArray?
        guard let nib = NSNib(nibNamed: "MainMenu", bundle: .main), nib.instantiate(withOwner: NSApplication.shared, topLevelObjects: &top) else { return [] }
        return (top as? [Any]) ?? []
    }
}
