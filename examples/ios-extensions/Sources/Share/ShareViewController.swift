import UIKit
import IOSExtShared

final class ShareViewController: UIViewController {
    override func viewDidAppear(_ animated: Bool) {
        super.viewDidAppear(animated)
        AppGroupStore().write("shared")
        extensionContext?.completeRequest(returningItems: nil)
    }
}
