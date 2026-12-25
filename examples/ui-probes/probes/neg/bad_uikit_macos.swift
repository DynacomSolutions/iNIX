import UIKit
// UIKit does not exist on native macOS: building this for macOS must fail.
func makeLabel() -> UILabel { UILabel() }
