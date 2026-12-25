// iOS-only symbol in a module that exists on watchOS: UIApplication is not available there.
import UIKit

public func openSettings() { UIApplication.shared.open(URL(string: "https://example.invalid")!) }
