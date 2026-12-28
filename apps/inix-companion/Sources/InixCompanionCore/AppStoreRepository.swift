import Foundation

public protocol AppStoreRepository: AnyObject, Sendable {
    func loadApps() -> [ManagedAppRecord]

    /// Run the complete read, mutation and atomic replacement under one lock.
    /// A throwing mutation leaves the original file intact.
    @discardableResult
    func updateApps<T>(_ change: (inout [ManagedAppRecord]) throws -> T) throws -> T
}

public enum RegistrationError: Error { case slotLimit }

public extension AppStoreRepository {
    @discardableResult
    func register(_ record: ManagedAppRecord) throws -> [ManagedAppRecord] {
        try updateApps { current in
            guard SlotTracker.canInstall(app: record, existingApps: current) == .allowed else {
                throw RegistrationError.slotLimit
            }
            if let index = current.firstIndex(where: { $0.bundleIdentifier == record.bundleIdentifier }) {
                current[index] = record
            } else {
                current.append(record)
            }
            return current
        }
    }
}

public final class FileBackedAppStoreRepository: AppStoreRepository {
    // UI, App Intents and BGTaskScheduler can create separate repository instances.
    private static let lock = NSLock()
    private let fileURL: URL

    public init(fileURL: URL? = nil) {
        let base = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask).first
            ?? FileManager.default.temporaryDirectory
        self.fileURL = fileURL ?? base.appendingPathComponent("InixCompanion/managed-apps.json")
    }

    private func read() throws -> [ManagedAppRecord] {
        do {
            let decoder = JSONDecoder()
            decoder.dateDecodingStrategy = .iso8601
            return try decoder.decode([ManagedAppRecord].self, from: Data(contentsOf: fileURL))
        } catch CocoaError.fileReadNoSuchFile {
            return []
        }
    }

    public func loadApps() -> [ManagedAppRecord] {
        Self.lock.lock()
        defer { Self.lock.unlock() }
        return (try? read()) ?? []
    }

    @discardableResult
    public func updateApps<T>(_ change: (inout [ManagedAppRecord]) throws -> T) throws -> T {
        Self.lock.lock()
        defer { Self.lock.unlock() }
        // Never overwrite an unreadable or corrupt store with an empty snapshot.
        let initial = try read()
        var current = initial
        let result = try change(&current)
        guard current != initial else { return result }
        try FileManager.default.createDirectory(at: fileURL.deletingLastPathComponent(),
                                                withIntermediateDirectories: true)
        let encoder = JSONEncoder()
        encoder.dateEncodingStrategy = .iso8601
        encoder.outputFormatting = [.sortedKeys]
        var options: Data.WritingOptions = .atomic
        #if os(iOS)
        options.insert(.completeFileProtectionUntilFirstUserAuthentication)
        #endif
        try encoder.encode(current).write(to: fileURL, options: options)
        return result
    }
}
