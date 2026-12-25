import UIKit

// UIKit does not exist on macOS (protected-data notifications are the file-protection signal on iOS and tvOS).
func bad() { _ = UIApplication.protectedDataDidBecomeAvailableNotification }
