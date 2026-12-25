import SwiftUI
import ShareCore

/// Observable state shared by the SwiftUI scenes. Every storage and OS call lives in its own file; this type only joins them.
@Observable @MainActor
final class LabModel {
    var status = "idle"
    var bookmarkedPath: String?
    var secret = ""
    var helperReply = ""
    var loginItemState = "unknown"

    private let bookmarks = BookmarkStore()
    private let keychain = KeychainStore(service: "uk.co.dynacom.inix.macoslab")

    var today: String {
        DateTools.format(Date(timeIntervalSince1970: 0), pattern: "yyyy-MM-dd", locale: Locale(identifier: "en_US_POSIX"), timeZone: TimeZone(identifier: "UTC")!)
    }

    var lastFolder: URL? { bookmarks.loadStored() }

    func chooseFolder() {
        let panel = NSOpenPanel()
        panel.canChooseDirectories = true
        panel.canChooseFiles = false
        guard panel.runModal() == .OK, let url = panel.url else { return }
        do {
            try bookmarks.store(url)
            bookmarkedPath = url.path
            status = "bookmark saved"
        } catch { status = "bookmark failed: \(error)" }
    }

    func revealLabFolder() {
        guard let url = bookmarks.loadStored() else { status = "no bookmark"; return }
        do {
            let names = try bookmarks.withAccess(url) { try FileManager.default.contentsOfDirectory(atPath: $0.path) }
            status = "\(names.count) entries"
        } catch { status = "access failed: \(error)" }
    }

    func saveSecret() {
        do { try keychain.save(account: "lab", secret: Data(secret.utf8)); status = "secret saved" } catch { status = "keychain failed: \(error)" }
    }

    func readSecret() {
        do { secret = String(decoding: try keychain.read(account: "lab"), as: UTF8.self); status = "secret read" } catch { status = "keychain failed: \(error)" }
    }

    func callHelper(_ text: String) async {
        helperReply = await HelperClient.reverse(text)
    }

    func ping() async {
        do {
            let code = try await LabNetwork.statusCode(host: "example.invalid", path: "/")
            status = "HTTP \(code)"
        } catch { status = "network failed: \(error)" }
    }

    func toggleLoginItem(_ on: Bool) {
        loginItemState = LoginItem.set(enabled: on)
    }
}
