import HealthKit
import SwiftUI

/// Workout session (INIX-003 row healthkit). The session delegate is an NSObject subclass, so the app carries Objective-C metadata on every slice.
@MainActor
final class WorkoutController {
    let store = HKHealthStore()
    private(set) var session: HKWorkoutSession?
    private let delegate = WorkoutDelegate()

    func start() throws {
        let configuration = HKWorkoutConfiguration()
        configuration.activityType = .running
        configuration.locationType = .outdoor
        let session = try HKWorkoutSession(healthStore: store, configuration: configuration)
        session.delegate = delegate
        let builder = session.associatedWorkoutBuilder()
        builder.dataSource = HKLiveWorkoutDataSource(healthStore: store, workoutConfiguration: configuration)
        session.startActivity(with: Date())
        self.session = session
    }

    func stop() { session?.end() }

    static var isAvailable: Bool { HKHealthStore.isHealthDataAvailable() }
}

final class WorkoutDelegate: NSObject, HKWorkoutSessionDelegate {
    func workoutSession(_ workoutSession: HKWorkoutSession, didChangeTo toState: HKWorkoutSessionState, from fromState: HKWorkoutSessionState, date: Date) {}
    func workoutSession(_ workoutSession: HKWorkoutSession, didFailWithError error: Error) {}
}

struct WorkoutView: View {
    @State private var controller = WorkoutController()
    @State private var message = "not started"

    var body: some View {
        VStack {
            Text(message).font(.footnote)
            Button("Start run") {
                do { try controller.start(); message = "running" } catch { message = "failed" }
            }
            Button("Stop") { controller.stop(); message = "stopped" }
        }
        .navigationTitle("Workout")
    }
}
