import ActivityKit
import Foundation

/// Every target links this module; it uses extension-safe API only (compiled with -application-extension).
public enum AppGroup {
    public static let id = "group.uk.co.dynacom.inix.iosext"
}

public struct AppGroupStore {
    public init() {}
    private var defaults: UserDefaults? { UserDefaults(suiteName: AppGroup.id) }
    public func write(_ value: String) { defaults?.set(value, forKey: "last") }
    public func read() -> String? { defaults?.string(forKey: "last") }
    public var containerURL: URL? { FileManager.default.containerURL(forSecurityApplicationGroupIdentifier: AppGroup.id) }
}

public struct ProbeAttributes: ActivityAttributes {
    public struct ContentState: Codable, Hashable {
        public var progress: Double
        public init(progress: Double) { self.progress = progress }
    }
    public var title: String
    public init(title: String) { self.title = title }
}
