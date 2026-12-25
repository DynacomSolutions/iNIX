import RealityKit
import SwiftUI
import UIKit

/// Checks look and pinch, 3D content in a window, and an immersive space.
struct ContentView: View {
    let tappedInSpace: Bool

    @Environment(\.openImmersiveSpace) private var openImmersiveSpace
    @Environment(\.dismissImmersiveSpace) private var dismissImmersiveSpace
    @State private var tappedCube = false
    @State private var openedSpace = false
    @State private var spaceIsOpen = false
    @State private var isBusy = false

    var body: some View {
        VStack(spacing: 24) {
            Text("iNIX Vision Test").font(.largeTitle)
            RealityView { content in content.add(TestEntity.cube()) }
                .frame(height: 220)
                .gesture(TapGesture().targetedToAnyEntity().onEnded { _ in tappedCube = true })
            Button(spaceIsOpen ? "Close the immersive space" : "Open the immersive space") {
                Task { await toggleSpace() }
            }
            .disabled(isBusy)
            VStack(alignment: .leading, spacing: 12) {
                CheckRow(title: "Look at the cube and pinch", done: tappedCube)
                CheckRow(title: "Open the immersive space", done: openedSpace)
                CheckRow(title: "Pinch a sphere in the space", done: tappedInSpace)
            }
            Text("\(UIDevice.current.model), visionOS \(UIDevice.current.systemVersion)")
                .font(.footnote)
                .foregroundStyle(.secondary)
        }
        .padding(32)
    }

    private func toggleSpace() async {
        isBusy = true
        defer { isBusy = false }
        if spaceIsOpen {
            await dismissImmersiveSpace()
            spaceIsOpen = false
        } else if case .opened = await openImmersiveSpace(id: SphereSpace.id) {
            spaceIsOpen = true
            openedSpace = true
        }
    }
}
