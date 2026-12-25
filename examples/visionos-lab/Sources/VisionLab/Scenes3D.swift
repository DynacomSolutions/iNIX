import SwiftUI
import RealityKit

/// Builds one interactive entity: mesh, material, collision and input target so that spatial gestures can hit it.
@MainActor func makeLabEntity(radius: Float = 0.08) -> ModelEntity {
    let entity = ModelEntity(mesh: .generateSphere(radius: radius), materials: [SimpleMaterial(color: .cyan, isMetallic: true)])
    entity.name = "lab-sphere"
    entity.components.set(InputTargetComponent())
    entity.components.set(CollisionComponent(shapes: [.generateSphere(radius: radius)]))
    entity.components.set(HoverEffectComponent())
    return entity
}

struct VolumeView: View {
    @State private var tapCount = 0

    var body: some View {
        RealityView { content in
            let sphere = makeLabEntity()
            sphere.position = [0, 0.1, 0]
            content.add(sphere)
            let box = ModelEntity(mesh: .generateBox(size: 0.1, cornerRadius: 0.01), materials: [SimpleMaterial(color: .orange, roughness: 0.4, isMetallic: false)])
            box.position = [0.15, 0.1, 0]
            content.add(box)
        }
        .gesture(SpatialTapGesture().targetedToAnyEntity().onEnded { value in
            tapCount += 1
            value.entity.scale *= 1.1
        })
        .gesture(DragGesture().targetedToAnyEntity().onChanged { value in
            value.entity.position = value.convert(value.location3D, from: .local, to: value.entity.parent!)
        })
        .overlay(alignment: .bottom) { Text("Taps: \(tapCount)").padding().glassBackgroundEffect() }
    }
}

struct ImmersiveView: View {
    @Environment(TrackingModel.self) private var tracking

    var body: some View {
        RealityView { content, attachments in
            // Anchor to the head pose, and to a table-like horizontal plane found by the system.
            let head = AnchorEntity(.head)
            head.position = [0, 0, -0.6]
            head.addChild(makeLabEntity(radius: 0.05))
            content.add(head)
            let table = AnchorEntity(.plane(.horizontal, classification: .table, minimumBounds: [0.3, 0.3]))
            table.addChild(makeLabEntity())
            content.add(table)
            if let hud = attachments.entity(for: "hud") {
                hud.position = [0, 1.4, -1]
                content.add(hud)
            }
        } update: { _, _ in
        } attachments: {
            Attachment(id: "hud") { Text(tracking.status).padding().glassBackgroundEffect() }
        }
        .task { await tracking.start() }
    }
}
