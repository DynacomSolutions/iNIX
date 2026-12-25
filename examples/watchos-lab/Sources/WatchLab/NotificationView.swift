import SwiftUI
import UserNotifications

/// Local notification (watchOS has no remote-registration API without a push entitlement, so only local delivery is exercised).
enum LabNotifications {
    static func schedule(after seconds: TimeInterval) async throws {
        let center = UNUserNotificationCenter.current()
        center.delegate = NotificationDelegate.shared
        _ = try await center.requestAuthorization(options: [.alert, .sound])
        let content = UNMutableNotificationContent()
        content.title = "Lab"
        content.body = "Timer finished"
        let request = UNNotificationRequest(identifier: "lab.timer", content: content, trigger: UNTimeIntervalNotificationTrigger(timeInterval: seconds, repeats: false))
        try await center.add(request)
    }
}

final class NotificationDelegate: NSObject, UNUserNotificationCenterDelegate {
    static let shared = NotificationDelegate()
    func userNotificationCenter(_ center: UNUserNotificationCenter, willPresent notification: UNNotification) async -> UNNotificationPresentationOptions { [.banner, .sound] }
}

struct NotificationView: View {
    var body: some View {
        Button("Notify in 5 s") { Task { try? await LabNotifications.schedule(after: 5) } }
            .navigationTitle("Notify")
    }
}
