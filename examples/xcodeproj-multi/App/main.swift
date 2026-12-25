import UIKit
import MultiKit

// 3.INIX-537 fixture: a UIKit app that links and embeds MultiKit.framework and embeds the MultiExt widget extension.
// UIScene lifecycle: from iOS 27 an app without it does not launch.
final class Delegate: UIResponder, UIApplicationDelegate {
    func application(_ application: UIApplication, configurationForConnecting session: UISceneSession, options: UIScene.ConnectionOptions) -> UISceneConfiguration {
        let c = UISceneConfiguration(name: nil, sessionRole: session.role); c.delegateClass = Scene.self; return c
    }
}
final class Scene: UIResponder, UIWindowSceneDelegate {
    var window: UIWindow?
    func scene(_ scene: UIScene, willConnectTo session: UISceneSession, options connectionOptions: UIScene.ConnectionOptions) {
        guard let ws = scene as? UIWindowScene else { return }
        let w = UIWindow(windowScene: ws)
        let vc = UIViewController(); let label = UILabel(frame: w.bounds)
        label.text = Greeting.text(for: "iNIX"); label.textAlignment = .center
        vc.view.backgroundColor = .systemBackground; vc.view.addSubview(label)
        w.rootViewController = vc; w.makeKeyAndVisible(); window = w
        print(label.text ?? "")
    }
}
UIApplicationMain(CommandLine.argc, CommandLine.unsafeArgv, nil, NSStringFromClass(Delegate.self))
