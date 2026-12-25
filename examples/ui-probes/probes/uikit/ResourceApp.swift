import UIKit

// Resource-backed variant: nib, image and colour come from the compiled bundle (xib2nib and the asset compiler).
@main
final class ResourceAppDelegate: UIResponder, UIApplicationDelegate {
    var window: UIWindow?
    func application(_ application: UIApplication, didFinishLaunchingWithOptions launchOptions: [UIApplication.LaunchOptionsKey: Any]?) -> Bool {
        let vc = ProbeViewController()
        let image = UIImage(named: "Image-Scales")
        let colour = UIColor(named: "Colour-SRGB")
        vc.view.backgroundColor = colour
        vc.view.addSubview(UIImageView(image: image))
        vc.title = NSLocalizedString("probe.title", bundle: .main, comment: "")
        #if os(iOS)
        _ = UINib(nibName: "BadgeView", bundle: .main).instantiate(withOwner: nil, options: nil)
        #endif
        #if os(visionOS)
        window = UIWindow(frame: .zero)  // UIScreen is unavailable on visionOS (found by 7.INIX-216)
        #else
        window = UIWindow(frame: UIScreen.main.bounds)
        #endif
        window?.rootViewController = UINavigationController(rootViewController: vc)
        return true
    }
}
