import UIKit

// 7.INIX-338: UIStoryboard (deprecated on visionOS, not removed) loading the ibtool-compiled Main.storyboardc. Compile and link only: nothing here has run.
// probe: storyboard
@MainActor func load() -> UIViewController? {
    UIStoryboard(name: "Main", bundle: .main).instantiateInitialViewController()
}

func runProbe() async {
    let vc = await load()
    print(vc as Any)
}
