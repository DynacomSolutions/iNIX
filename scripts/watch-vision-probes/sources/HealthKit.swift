import HealthKit

// 7.INIX-290: HKHealthStore availability and a read authorisation request on visionOS. Compile and link only: nothing here has run.
// probe: healthkit
func runProbe() async {
    guard HKHealthStore.isHealthDataAvailable(), let steps = HKQuantityType.quantityType(forIdentifier: .stepCount) else { return }
    try? await HKHealthStore().requestAuthorization(toShare: [], read: [steps])
}
