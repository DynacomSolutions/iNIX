import SwiftUI
import ShareCore

struct MainWindow: View {
    @Environment(\.openWindow) private var openWindow
    @Environment(\.openImmersiveSpace) private var openImmersiveSpace
    @Environment(\.dismissImmersiveSpace) private var dismissImmersiveSpace
    @Environment(TrackingModel.self) private var tracking
    @State private var immersed = false
    @State private var tab = Tab.scenes

    enum Tab: Hashable { case scenes, tracking }

    var body: some View {
        TabView(selection: $tab) {
            NavigationStack {
                List {
                    Button("Open volume") { openWindow(id: SceneID.volume) }
                    Button(immersed ? "Leave immersive space" : "Enter immersive space") {
                        Task { await toggleImmersion() }
                    }
                    // ShareCore is linked, not copied: these calls come from the shared package.
                    Text("Built \(DateTools.iso8601(Date(timeIntervalSince1970: 0)))")
                    Text("Hex \(FoundationKit.hex(Data([0xCA, 0xFE])))")
                }
                .navigationTitle("visionOS lab")
            }
            .tabItem { Label("Scenes", systemImage: "cube") }
            .tag(Tab.scenes)

            TrackingView()
                .tabItem { Label("Tracking", systemImage: "hand.point.up.left") }
                .tag(Tab.tracking)
        }
        // Ornament: a control strip attached below the window.
        .ornament(attachmentAnchor: .scene(.bottom)) {
            HStack {
                Button("Volume", systemImage: "cube") { openWindow(id: SceneID.volume) }
                Button("Space", systemImage: "visionpro") { Task { await toggleImmersion() } }
            }
            .padding()
            .glassBackgroundEffect()
        }
    }

    @MainActor private func toggleImmersion() async {
        if immersed {
            await dismissImmersiveSpace()
            immersed = false
        } else if case .opened = await openImmersiveSpace(id: SceneID.immersive) {
            immersed = true
        }
    }
}
