import UIKit

// 2.INIX-500: the xctest host with the UIScene life cycle. Apps built with the 27.0 SDK abort at launch without a scene manifest
// ("UIScene life cycle is required for apps built with this SDK", seen in 2.INIX-490). Same view as ui-probes ProgrammaticApp.swift.
@main
final class SceneAppDelegate: UIResponder, UIApplicationDelegate {
    func application(_ application: UIApplication, configurationForConnecting connectingSceneSession: UISceneSession, options: UIScene.ConnectionOptions) -> UISceneConfiguration {
        UISceneConfiguration(name: "Default Configuration", sessionRole: connectingSceneSession.role)
    }
}

@objc(SceneDelegate)
final class SceneDelegate: UIResponder, UIWindowSceneDelegate {
    var window: UIWindow?
    func scene(_ scene: UIScene, willConnectTo session: UISceneSession, options connectionOptions: UIScene.ConnectionOptions) {
        guard let windowScene = scene as? UIWindowScene else { return }
        let window = UIWindow(windowScene: windowScene)
        window.rootViewController = makeNavigation()
        window.makeKeyAndVisible()
        self.window = window
    }
}
