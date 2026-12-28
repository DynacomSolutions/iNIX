// Compile and run with scripts/darwinuser/clock_parity.py.
// The parent brackets each wait with the Linux monotonic clock.
import Darwin
import Dispatch

@main struct ClockParity {
    static func dispatchWait(_ ns: UInt64) {
        let semaphore = DispatchSemaphore(value: 0)
        guard semaphore.wait(timeout: .now() + .nanoseconds(Int(ns))) == .timedOut else { exit(3) }
    }

    static func main() async throws {
        var tb = mach_timebase_info_data_t()
        guard mach_timebase_info(&tb) == KERN_SUCCESS else { exit(1) }
        print("timebase", tb.numer, tb.denom)
        fflush(stdout)
        let continuous = ContinuousClock()
        while let line = readLine() {
            let fields = line.split(separator: " ")
            guard fields.count == 2, let ns = UInt64(fields[1]) else { exit(2) }
            let start = mach_absolute_time()
            let cstart = mach_continuous_time()
            let dstart = DispatchTime.now().uptimeNanoseconds
            let instant = continuous.now
            switch fields[0] {
            case "task":
                try await Task.sleep(nanoseconds: ns)
            case "continuous":
                try await continuous.sleep(until: instant.advanced(by: .nanoseconds(Int64(ns))))
            case "dispatch":
                dispatchWait(ns)
            default:
                exit(4)
            }
            let duration = instant.duration(to: continuous.now).components
            let dispatch = DispatchTime.now().uptimeNanoseconds - dstart
            let elapsed = mach_continuous_time() - cstart
            let absolute = mach_absolute_time() - start
            print(fields[0], absolute, elapsed, dispatch, duration.seconds * 1_000_000_000 + duration.attoseconds / 1_000_000_000)
            fflush(stdout)
        }
    }
}
