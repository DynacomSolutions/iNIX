import Foundation

/// App Groups: shared container directory and shared UserDefaults. UserDefaults is a required-reason API (privacy manifest).
public enum GroupProbe {
    public static let groupID = "group.uk.co.dynacom.inix.syscaps"

    public static func containerURL() -> URL? { FileManager.default.containerURL(forSecurityApplicationGroupIdentifier: groupID) }

    public static func shared() -> UserDefaults? { UserDefaults(suiteName: groupID) }
}
