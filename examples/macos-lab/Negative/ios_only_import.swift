import UIKit

// UIKit does not exist for native macOS (only under iOSSupport, for Mac Catalyst): this must compile for iOS and fail for macOS.
@MainActor func iosOnlyLabel() -> UILabel { UILabel() }
