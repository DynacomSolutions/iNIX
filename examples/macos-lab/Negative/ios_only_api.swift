import SwiftUI

// navigationBarTitleDisplayMode is API_UNAVAILABLE(macos): this must compile for iOS and fail for macOS.
@MainActor func iosOnlyTitleMode() -> some View { Text("x").navigationBarTitleDisplayMode(.inline) }
