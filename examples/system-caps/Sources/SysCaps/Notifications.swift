import Foundation
import UserNotifications

/// UserNotifications: local scheduling plus the APNs registration call. Delivery needs a real APNs key and device (service fixture, not run).
public enum NotifyProbe {
    public static func requestAuthorisation() async throws -> Bool {
        try await UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .badge, .sound])
    }

    public static func schedule(id: String) async throws {
        let content = UNMutableNotificationContent()
        #if os(tvOS)
        content.badge = 1  // title, body and sound are unavailable on tvOS (compile error in the 27.0 SDK); only the badge exists
        #else
        content.title = "Probe"
        content.body = "Scheduled by the system-capability probe"
        #endif
        let trigger = UNTimeIntervalNotificationTrigger(timeInterval: 60, repeats: false)
        try await UNUserNotificationCenter.current().add(UNNotificationRequest(identifier: id, content: content, trigger: trigger))
    }
}
