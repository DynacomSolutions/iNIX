import SwiftUI
import UIKit

enum SceneID {
    static let detail = "detail"
}

/// UIKit entry points a SwiftUI app still needs: scene configuration for multiple windows.
final class AppDelegate: NSObject, UIApplicationDelegate {
    func application(_ application: UIApplication, configurationForConnecting connectingSceneSession: UISceneSession, options: UIScene.ConnectionOptions) -> UISceneConfiguration {
        let config = UISceneConfiguration(name: "Default Configuration", sessionRole: connectingSceneSession.role)
        config.delegateClass = SceneDelegate.self
        return config
    }
}

final class SceneDelegate: UIResponder, UIWindowSceneDelegate {
    func scene(_ scene: UIScene, willConnectTo session: UISceneSession, options connectionOptions: UIScene.ConnectionOptions) {
        guard let windowScene = scene as? UIWindowScene else { return }
        // iPad windows may be resized; stay usable at 320 by 480 points.
        windowScene.sizeRestrictions?.minimumSize = CGSize(width: 320, height: 480)
    }
}

@main
struct IOSLabApp: App {
    @UIApplicationDelegateAdaptor(AppDelegate.self) private var delegate

    var body: some Scene {
        WindowGroup {
            RootView()
        }
        // A second window kind: iPad opens it as its own scene, iPhone presents it in place.
        WindowGroup("Detail", id: SceneID.detail, for: String.self) { $topic in
            DetailView(topic: topic ?? "none")
        }
    }
}
