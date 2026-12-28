import UIKit

// Target app of the Xcode-built reference (2.INIX-186). Same bundle id as the Linux-built UIProbe host that the UI test drives.
@main
final class AppDelegate: UIResponder, UIApplicationDelegate {
    func application(_ application: UIApplication, configurationForConnecting session: UISceneSession,
                     options: UIScene.ConnectionOptions) -> UISceneConfiguration {
        let config = UISceneConfiguration(name: nil, sessionRole: session.role)
        config.delegateClass = SceneDelegate.self
        return config
    }
}

final class SceneDelegate: UIResponder, UIWindowSceneDelegate {
    var window: UIWindow?

    func scene(_ scene: UIScene, willConnectTo session: UISceneSession, options: UIScene.ConnectionOptions) {
        guard let scene = scene as? UIWindowScene else { return }
        let window = UIWindow(windowScene: scene)
        let controller = UIViewController()
        let ready = UILabel()
        ready.text = "Ready"
        ready.textAlignment = .center
        controller.view = ready
        window.rootViewController = controller
        window.makeKeyAndVisible()
        self.window = window
    }
}
