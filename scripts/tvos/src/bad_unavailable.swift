import UIKit
// batteryLevel is unavailable on tvOS: must not compile for tvOS.
func f() -> Float { UIDevice.current.batteryLevel }
