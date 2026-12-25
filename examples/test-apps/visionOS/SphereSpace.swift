import RealityKit
import SwiftUI
import UIKit

/// Five spheres in front of the wearer, at eye height.
struct SphereSpace: View {
    static let id = "spheres"

    @Binding var tapped: Bool

    var body: some View {
        RealityView { content in
            for index in 0..<5 {
                let sphere = TestEntity.sphere()
                sphere.position = [Float(index - 2) * 0.4, 1.4, -1.5]
                content.add(sphere)
            }
        }
        .gesture(TapGesture().targetedToAnyEntity().onEnded { value in
            value.entity.scale *= 1.2
            tapped = true
        })
    }
}

/// Entities that the wearer can look at and pinch.
@MainActor
enum TestEntity {
    static func cube() -> ModelEntity { make(.generateBox(size: 0.12, cornerRadius: 0.01), .systemBlue) }
    static func sphere() -> ModelEntity { make(.generateSphere(radius: 0.1), .systemRed) }

    private static func make(_ mesh: MeshResource, _ colour: UIColor) -> ModelEntity {
        let entity = ModelEntity(mesh: mesh, materials: [SimpleMaterial(color: colour, isMetallic: false)])
        entity.generateCollisionShapes(recursive: false)
        entity.components.set([InputTargetComponent(), HoverEffectComponent()])
        return entity
    }
}
