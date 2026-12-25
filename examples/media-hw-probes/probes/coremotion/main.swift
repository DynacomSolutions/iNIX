import CoreMotion

// CMMotionManager is unavailable on macOS and CoreMotion is absent on tvOS; macOS gets the headphone motion manager.
@main struct Probe {
    static func main() {
        #if os(macOS)
        let h = CMHeadphoneMotionManager()
        if h.isDeviceMotionAvailable { h.startDeviceMotionUpdates() }
        #else
        let m = CMMotionManager()
        if m.isAccelerometerAvailable { m.startAccelerometerUpdates() }
        #endif
    }
}
