import UIKit

// UIKit programmatic probes for iOS and tvOS. Compile-only: nothing here has run.

final class ProbeViewController: UIViewController {
    let label = UILabel()
    let button = UIButton(type: .system)

    override func viewDidLoad() {
        super.viewDidLoad()
        // probe: uikit-dynamic-type
        label.font = UIFont.preferredFont(forTextStyle: .body)
        label.adjustsFontForContentSizeCategory = true
        label.numberOfLines = 0
        // probe: uikit-a11y
        label.isAccessibilityElement = true
        label.accessibilityLabel = "Counter"
        label.accessibilityValue = "0"
        label.accessibilityTraits = [.header, .updatesFrequently]
        button.setTitle("Add", for: .normal)
        button.accessibilityHint = "Increases the counter"
        button.accessibilityTraits.insert(.button)
        button.accessibilityCustomActions = [UIAccessibilityCustomAction(name: "Reset") { _ in true }]
        view.accessibilityCustomRotors = [
            UIAccessibilityCustomRotor(name: "Headings") { _ in UIAccessibilityCustomRotorItemResult(targetElement: self.label, targetRange: nil) }
        ]
        view.accessibilityElements = [label, button]
        // probe: uikit-rtl
        view.semanticContentAttribute = .forceRightToLeft
        let stack = UIStackView(arrangedSubviews: [label, button])
        stack.axis = .vertical
        stack.directionalLayoutMargins = NSDirectionalEdgeInsets(top: 8, leading: 16, bottom: 8, trailing: 16)
        stack.isLayoutMarginsRelativeArrangement = true
        view.addSubview(stack)
        NotificationCenter.default.addObserver(forName: UIAccessibility.reduceMotionStatusDidChangeNotification, object: nil, queue: .main) { _ in }
        NotificationCenter.default.addObserver(forName: UIContentSizeCategory.didChangeNotification, object: nil, queue: .main) { _ in }
    }

    var motionAllowed: Bool { !UIAccessibility.isReduceMotionEnabled }
    var isRTL: Bool { view.effectiveUserInterfaceLayoutDirection == .rightToLeft }
    var isVoiceOver: Bool { UIAccessibility.isVoiceOverRunning }
    var itemsText: String { String(format: NSLocalizedString("probe.items %lld", comment: ""), 3) }
}

/// probe: uikit-navigation
@MainActor func makeNavigation() -> UINavigationController {
    let nav = UINavigationController(rootViewController: ProbeViewController())
    nav.pushViewController(ProbeViewController(), animated: false)
    return nav
}
