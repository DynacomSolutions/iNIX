// Loads a nib written by scripts/ib/xib2nib.py in UIKit and prints whether the outlets connected (4.INIX-462).
// Built with -module-name IBFixtures so that the nib's "IBFixtures.BadgeView" resolves. Usage: ios <BadgeView.nib>
import UIKit

final class BadgeView: UIView {
    @IBOutlet weak var captionLabel: UILabel!
    @IBOutlet weak var iconView: UIImageView!
}

let data = try! Data(contentsOf: URL(fileURLWithPath: CommandLine.arguments[1]))
let objects = UINib(data: data, bundle: nil).instantiate(withOwner: nil, options: nil)
let badge = objects.compactMap { $0 as? BadgeView }.first
print("objects=\(objects.count) badge=\(badge != nil)")
print("captionLabel=\(badge?.captionLabel != nil) text=\(badge?.captionLabel?.text ?? "nil")")
print("iconView=\(badge?.iconView != nil)")
print("subviews=\(badge?.subviews.count ?? -1) constraints=\(badge?.constraints.count ?? -1)")
exit(badge?.captionLabel != nil && badge?.iconView != nil ? 0 : 1)
