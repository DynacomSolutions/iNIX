import SwiftUI
import ARKit

/// Hand and world tracking through ARKit's visionOS API. Needs NSHandsTrackingUsageDescription and
/// NSWorldSensingUsageDescription in Info.plist and only delivers data inside an open immersive space.
@Observable @MainActor
final class TrackingModel {
    var status = "idle"
    var leftHandTracked = false
    private let session = ARKitSession()
    private let hands = HandTrackingProvider()
    private let world = WorldTrackingProvider()

    static var supported: Bool { HandTrackingProvider.isSupported && WorldTrackingProvider.isSupported }

    func start() async {
        guard Self.supported else { status = "tracking not supported"; return }
        let result = await session.requestAuthorization(for: [.handTracking, .worldSensing])
        guard result.values.allSatisfy({ $0 == .allowed }) else { status = "not authorised"; return }
        do {
            try await session.run([hands, world])
        } catch {
            status = "session failed: \(error)"
            return
        }
        status = "running"
        for await update in hands.anchorUpdates where update.anchor.chirality == .left {
            leftHandTracked = update.anchor.isTracked
        }
    }

    func stop() { session.stop(); status = "stopped" }
}

struct TrackingView: View {
    @Environment(TrackingModel.self) private var tracking

    var body: some View {
        Form {
            LabeledContent("Supported", value: TrackingModel.supported ? "yes" : "no")
            LabeledContent("State", value: tracking.status)
            LabeledContent("USD root depth", value: "\(usdRootDepth())")
            LabeledContent("Left hand tracked", value: tracking.leftHandTracked ? "yes" : "no")
        }
    }
}
