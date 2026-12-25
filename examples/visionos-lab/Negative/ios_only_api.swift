import UIKit

// UIDevice.orientation is API_UNAVAILABLE(tvos, visionos): this must compile for iOS and fail for visionOS.
@MainActor func iosOnlyOrientation() -> UIDeviceOrientation { UIDevice.current.orientation }
