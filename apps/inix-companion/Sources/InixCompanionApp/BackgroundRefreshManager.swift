import Foundation
import InixCompanionCore
#if canImport(BackgroundTasks)
import BackgroundTasks
#endif
#if canImport(UserNotifications)
import UserNotifications
#endif

public final class BackgroundRefreshManager {
    public static let shared = BackgroundRefreshManager()
    public static let taskIdentifier = RefreshPolicyConstants.backgroundRefreshTaskIdentifier

    private init() {}

    public func registerTasks() {
        #if canImport(BackgroundTasks)
        BGTaskScheduler.shared.register(forTaskWithIdentifier: Self.taskIdentifier, using: nil) { task in
            guard let refreshTask = task as? BGAppRefreshTask else {
                task.setTaskCompleted(success: false)
                return
            }
            self.handle(refreshTask)
        }
        #endif
    }

    public func scheduleNextRefresh(after interval: TimeInterval = 4 * 3600) {
        #if canImport(BackgroundTasks)
        let request = BGAppRefreshTaskRequest(identifier: Self.taskIdentifier)
        request.earliestBeginDate = Date(timeIntervalSinceNow: interval)
        try? BGTaskScheduler.shared.submit(request)
        #endif
    }

    public func dispatchNotification(_ decision: NotificationDecision) async {
        #if canImport(UserNotifications)
        let center = UNUserNotificationCenter.current()
        switch decision {
        case .none:
            return
        case let .sendImmediateFailureAlert(title, body):
            let content = UNMutableNotificationContent()
            content.title = title
            content.body = body
            content.sound = .default
            let request = UNNotificationRequest(
                identifier: "inix-refresh-failure-\(UUID().uuidString)",
                content: content,
                trigger: nil
            )
            try? await center.add(request)
        case let .scheduleExpiryWarning(fireAt, title, body):
            let interval = max(1, fireAt.timeIntervalSinceNow)
            let content = UNMutableNotificationContent()
            content.title = title
            content.body = body
            content.sound = .default
            let trigger = UNTimeIntervalNotificationTrigger(timeInterval: interval, repeats: false)
            let request = UNNotificationRequest(
                identifier: "inix-expiry-warning-\(UUID().uuidString)",
                content: content,
                trigger: trigger
            )
            try? await center.add(request)
        }
        #endif
    }

    #if canImport(BackgroundTasks)
    private func handle(_ task: BGAppRefreshTask) {
        scheduleNextRefresh()

        let work = Task { @MainActor in
            let model = CompanionAppModel()
            await model.refreshAll(force: false)
            task.setTaskCompleted(success: true)
        }

        task.expirationHandler = {
            work.cancel()
            task.setTaskCompleted(success: false)
        }
    }
    #endif
}
