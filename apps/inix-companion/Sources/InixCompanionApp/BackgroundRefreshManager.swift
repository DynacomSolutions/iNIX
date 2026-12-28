import Foundation
import InixCompanionCore
#if canImport(BackgroundTasks)
import BackgroundTasks
#endif
#if canImport(UserNotifications)
import UserNotifications
#endif

#if canImport(BackgroundTasks)
/// The launch callback hands off the task before the work starts. Only the
/// winner of the completion/expiration race can take it out of this box.
private final class AtomicTaskCompletionGuard: @unchecked Sendable {
    private let lock = NSLock()
    private var task: BGAppRefreshTask?

    init(_ task: BGAppRefreshTask) {
        self.task = task
    }

    func complete(success: Bool) {
        lock.lock()
        let pending = task
        task = nil
        lock.unlock()
        pending?.setTaskCompleted(success: success)
    }
}
#endif

public final class BackgroundRefreshManager: @unchecked Sendable {
    public static let shared = BackgroundRefreshManager()
    public static let taskIdentifier = RefreshPolicyConstants.backgroundRefreshTaskIdentifier

    private init() {}

    public static func expiryNotificationIdentifier(for bundleIdentifier: String) -> String {
        "inix.expiry.\(bundleIdentifier)"
    }

    public static func failureNotificationIdentifier(for bundleIdentifier: String) -> String {
        "inix.failure.\(bundleIdentifier)"
    }

    public func registerTasks() {
        #if canImport(BackgroundTasks)
        BGTaskScheduler.shared.register(forTaskWithIdentifier: Self.taskIdentifier, using: .main) { task in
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

    public func cancelNotifications(for bundleIdentifier: String) {
        #if canImport(UserNotifications)
        let identifiers = [
            Self.expiryNotificationIdentifier(for: bundleIdentifier),
            Self.failureNotificationIdentifier(for: bundleIdentifier),
        ]
        let center = UNUserNotificationCenter.current()
        center.removePendingNotificationRequests(withIdentifiers: identifiers)
        center.removeDeliveredNotifications(withIdentifiers: identifiers)
        #endif
    }

    public func dispatchNotification(_ decision: NotificationDecision, bundleIdentifier: String = "global") async {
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
                identifier: Self.failureNotificationIdentifier(for: bundleIdentifier),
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
                identifier: Self.expiryNotificationIdentifier(for: bundleIdentifier),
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

        let completionGuard = AtomicTaskCompletionGuard(task)

        let work = Task { @MainActor in
            let model = CompanionAppModel()
            let succeeded = await model.refreshAll(force: false)
            completionGuard.complete(success: succeeded)
        }

        task.expirationHandler = {
            work.cancel()
            completionGuard.complete(success: false)
        }
    }
    #endif
}
