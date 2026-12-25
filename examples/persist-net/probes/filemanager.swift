import Foundation

// File storage: app-group container, UserDefaults suite, data protection, file coordination, disk space and timestamps (privacy-manifest API categories).
func runProbe() async {
    let fm = FileManager.default
    let group = "group.uk.co.dynacom.inix.persistnet"
    let shared = fm.containerURL(forSecurityApplicationGroupIdentifier: group)
    let defaults = UserDefaults(suiteName: group)
    defaults?.set(["a": 1], forKey: "probe.state")

    guard let support = try? fm.url(for: .applicationSupportDirectory, in: .userDomainMask, appropriateFor: nil, create: true) else { return }
    let file = (shared ?? support).appendingPathComponent("probe.bin")
    do {
        try Data("x".utf8).write(to: file, options: [.atomic, .completeFileProtection])
        try fm.setAttributes([.protectionKey: FileProtectionType.completeUntilFirstUserAuthentication], ofItemAtPath: file.path)
        var values = URLResourceValues()
        values.isExcludedFromBackup = true
        var mutable = file
        try mutable.setResourceValues(values)
        let stamps = try fm.attributesOfItem(atPath: file.path)[.modificationDate] as? Date
#if os(tvOS) || os(watchOS)
        // volumeAvailableCapacityForImportantUsage is not in the tvOS or watchOS SDK (found by the first tvOS build and by 7.INIX-215).
        let free = try support.resourceValues(forKeys: [.volumeAvailableCapacityKey]).volumeAvailableCapacity
#else
        let free = try support.resourceValues(forKeys: [.volumeAvailableCapacityForImportantUsageKey]).volumeAvailableCapacityForImportantUsage
#endif
        print(stamps as Any, free as Any)
    } catch let e as CocoaError {
        print("denied", e.code == .fileWriteNoPermission, "missing", e.code == .fileNoSuchFile, "full", e.code == .fileWriteOutOfSpace)
    } catch {
        print(error)
    }
    NSFileCoordinator().coordinate(readingItemAt: file, options: [], error: nil) { print($0) }
#if os(macOS)
    // Security-scoped bookmarks exist on macOS only; the sandbox needs com.apple.security.files.user-selected.read-write for the source URL.
    _ = try? file.bookmarkData(options: .withSecurityScope, includingResourceValuesForKeys: nil, relativeTo: nil)
#endif
}
