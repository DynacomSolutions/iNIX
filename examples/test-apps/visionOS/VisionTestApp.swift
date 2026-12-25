import SwiftUI

@main
struct VisionTestApp: App {
    @State private var tappedInSpace = false

    var body: some Scene {
        WindowGroup { ContentView(tappedInSpace: tappedInSpace) }
            .defaultSize(width: 640, height: 640)
        ImmersiveSpace(id: SphereSpace.id) { SphereSpace(tapped: $tappedInSpace) }
    }
}
