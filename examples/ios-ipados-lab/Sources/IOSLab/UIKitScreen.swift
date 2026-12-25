import SwiftUI
import UIKit
import ShareCore

/// Loaded from the compiled BadgeView.nib; outlets are connected by the nib.
final class BadgeView: UIView {
    @IBOutlet weak var captionLabel: UILabel!
    @IBOutlet weak var iconView: UIImageView!
}

/// A UIKit screen: programmatic stack view plus a nib view, adapting to trait changes.
final class LabViewController: UIViewController {
    private let stack = UIStackView()
    private let status = UILabel()

    override func viewDidLoad() {
        super.viewDidLoad()
        view.backgroundColor = .systemBackground
        stack.axis = .vertical
        stack.spacing = 12
        stack.translatesAutoresizingMaskIntoConstraints = false
        status.numberOfLines = 0
        status.font = .preferredFont(forTextStyle: .body)
        status.adjustsFontForContentSizeCategory = true
        stack.addArrangedSubview(status)
        if let badge = Bundle.main.loadNibNamed("BadgeView", owner: nil)?.first as? BadgeView {
            badge.captionLabel.text = NSLocalizedString("greeting", comment: "Greeting")
            stack.addArrangedSubview(badge)
        }
        view.addSubview(stack)
        NSLayoutConstraint.activate([
            stack.leadingAnchor.constraint(equalTo: view.safeAreaLayoutGuide.leadingAnchor, constant: 16),
            stack.trailingAnchor.constraint(equalTo: view.safeAreaLayoutGuide.trailingAnchor, constant: -16),
            stack.topAnchor.constraint(equalTo: view.safeAreaLayoutGuide.topAnchor, constant: 16)])
        registerForTraitChanges([UITraitHorizontalSizeClass.self]) { (self: LabViewController, _) in self.refresh() }
        refresh()
    }

    private func refresh() {
        let idiom = traitCollection.userInterfaceIdiom == .pad ? "iPad" : "iPhone"
        let width = traitCollection.horizontalSizeClass == .compact ? "compact" : "regular"
        status.text = "\(idiom), \(width) width, \(FoundationKit.hex(Data(idiom.utf8)))"
    }
}

struct UIKitScreen: UIViewControllerRepresentable {
    func makeUIViewController(context: Context) -> LabViewController { LabViewController() }
    func updateUIViewController(_ controller: LabViewController, context: Context) {}
}
