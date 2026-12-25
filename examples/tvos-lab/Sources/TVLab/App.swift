import SwiftUI

@main
struct TVLabApp: App {
    @State private var remote = RemoteLog()

    var body: some Scene {
        WindowGroup {
            RootView()
                .environment(remote)
        }
    }
}
