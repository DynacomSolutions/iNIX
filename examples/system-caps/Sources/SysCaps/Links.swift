import Foundation

/// Deep links (custom scheme) and universal links (https on an associated domain). The routing is pure Foundation.
public enum LinkProbe {
    public static let scheme = "inixcaps"
    public static let domain = "caps.inix.example"

    public enum Route: Equatable, Sendable { case note(String), settings }

    public static func route(_ url: URL) -> Route? {
        let isDeep = url.scheme == scheme
        let isUniversal = url.scheme == "https" && url.host == domain
        guard isDeep || isUniversal else { return nil }
        let parts = (isDeep ? [url.host ?? ""] : []) + url.pathComponents.filter { $0 != "/" }
        switch parts.first {
        case "note": return parts.count > 1 ? .note(parts[1]) : nil
        case "settings": return .settings
        default: return nil
        }
    }

    public static func route(_ activity: NSUserActivity) -> Route? {
        activity.activityType == NSUserActivityTypeBrowsingWeb ? activity.webpageURL.flatMap(route) : nil
    }
}
