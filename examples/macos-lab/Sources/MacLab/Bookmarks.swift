import Foundation

enum BookmarkError: Error { case stale, denied }

/// App-scoped security-scoped bookmarks. Needs com.apple.security.app-sandbox and com.apple.security.files.bookmarks.app-scope;
/// the user's choice comes from a panel, so com.apple.security.files.user-selected.read-write is needed too.
struct BookmarkStore {
    static let key = "lab.folder.bookmark"
    var defaults: UserDefaults { .standard }

    func make(for url: URL) throws -> Data {
        try url.bookmarkData(options: .withSecurityScope, includingResourceValuesForKeys: nil, relativeTo: nil)
    }

    func resolve(_ data: Data) throws -> URL {
        var stale = false
        let url = try URL(resolvingBookmarkData: data, options: .withSecurityScope, relativeTo: nil, bookmarkDataIsStale: &stale)
        if stale { throw BookmarkError.stale }
        return url
    }

    func store(_ url: URL) throws {
        defaults.set(try make(for: url), forKey: Self.key)
    }

    func loadStored() -> URL? {
        guard let data = defaults.data(forKey: Self.key) else { return nil }
        return try? resolve(data)
    }

    /// Opens the scope, runs `body`, and closes the scope even when `body` throws.
    func withAccess<T>(_ url: URL, _ body: (URL) throws -> T) throws -> T {
        guard url.startAccessingSecurityScopedResource() else { throw BookmarkError.denied }
        defer { url.stopAccessingSecurityScopedResource() }
        return try body(url)
    }
}
