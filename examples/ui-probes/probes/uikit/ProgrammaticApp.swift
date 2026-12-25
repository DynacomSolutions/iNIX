import UIKit

@main
final class ProgrammaticAppDelegate: UIResponder, UIApplicationDelegate {
    var window: UIWindow?
    func application(_ application: UIApplication, didFinishLaunchingWithOptions launchOptions: [UIApplication.LaunchOptionsKey: Any]?) -> Bool {
        #if os(visionOS)
        window = UIWindow(frame: .zero)  // UIScreen is unavailable on visionOS (found by 7.INIX-216)
        #else
        window = UIWindow(frame: UIScreen.main.bounds)
        #endif
        window?.rootViewController = makeNavigation()
        window?.makeKeyAndVisible()
        return true
    }
}
