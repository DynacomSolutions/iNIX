import SwiftUI

@main
struct WatchLabApp: App {
    @State private var lab = LabModel()

    var body: some Scene {
        WindowGroup {
            RootView().environment(lab)
        }
    }
}
