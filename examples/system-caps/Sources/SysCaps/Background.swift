// BackgroundTasks is unavailable on macOS and watchOS (inventory row backgroundtasks); Sources/Negatives holds the proof.
#if os(iOS) || os(tvOS) || os(visionOS)
import Foundation
import BackgroundTasks

public enum BackgroundProbe {
    public static let refreshID = "uk.co.dynacom.inix.syscaps.refresh"
    public static let processingID = "uk.co.dynacom.inix.syscaps.processing"

    public static func register() {
        for id in [refreshID, processingID] {
            _ = BGTaskScheduler.shared.register(forTaskWithIdentifier: id, using: nil) { task in task.setTaskCompleted(success: true) }
        }
    }

    public static func schedule() throws {
        let refresh = BGAppRefreshTaskRequest(identifier: refreshID)
        refresh.earliestBeginDate = Date(timeIntervalSinceNow: 900)
        try BGTaskScheduler.shared.submit(refresh)
        let processing = BGProcessingTaskRequest(identifier: processingID)
        processing.requiresNetworkConnectivity = true
        try BGTaskScheduler.shared.submit(processing)
    }
}
#endif
