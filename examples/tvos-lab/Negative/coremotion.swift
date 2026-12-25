import CoreMotion

// CoreMotion is not part of the tvOS SDK: this must compile for iOS and fail for tvOS.
func motionAvailable() -> Bool { CMMotionManager().isAccelerometerAvailable }
