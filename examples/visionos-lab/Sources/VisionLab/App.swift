import SwiftUI
import ShareCore

enum SceneID {
    static let main = "lab-main"
    static let volume = "lab-volume"
    static let immersive = "lab-immersive"
}

@main
struct VisionLabApp: App {
    @State private var style: any ImmersionStyle = .mixed
    @State private var tracking = TrackingModel()

    var body: some Scene {
        // Plain window, glass background by default on visionOS.
        WindowGroup(id: SceneID.main) {
            MainWindow().environment(tracking)
        }
        .defaultSize(width: 720, height: 480)

        // Volume: a bounded 3D window.
        WindowGroup(id: SceneID.volume) {
            VolumeView()
        }
        .windowStyle(.volumetric)
        .defaultSize(width: 0.5, height: 0.5, depth: 0.5, in: .meters)

        // Immersive space; the style is chosen at run time from three supported values.
        ImmersiveSpace(id: SceneID.immersive) {
            ImmersiveView().environment(tracking)
        }
        .immersionStyle(selection: $style, in: .mixed, .progressive, .full)
    }
}
