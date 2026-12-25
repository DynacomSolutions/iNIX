import UIKit

// UIDevice.orientation is API_UNAVAILABLE(tvos, visionos): this must compile for iOS and fail for tvOS.
@MainActor func iosOnlyOrientation() -> UIDeviceOrientation { UIDevice.current.orientation }
