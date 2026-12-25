import SwiftUI
import GameController

/// GameController on tvOS: extended gamepads, the Siri Remote as a micro gamepad, and wireless discovery.
@MainActor @Observable
final class ControllerModel {
    var names: [String] = []
    var lastButton = "none"
    private var tokens: [any NSObjectProtocol] = []

    func start() {
        let nc = NotificationCenter.default
        tokens.append(nc.addObserver(forName: .GCControllerDidConnect, object: nil, queue: .main) { [weak self] _ in
            MainActor.assumeIsolated { self?.attachAll() }
        })
        tokens.append(nc.addObserver(forName: .GCControllerDidDisconnect, object: nil, queue: .main) { [weak self] _ in
            MainActor.assumeIsolated { self?.refresh() }
        })
        GCController.shouldMonitorBackgroundEvents = false
        Task { await GCController.startWirelessControllerDiscovery() }
        attachAll()
    }

    private func attachAll() { GCController.controllers().forEach(attach) }

    private func refresh() { names = GCController.controllers().map { $0.vendorName ?? "controller" } }

    private func attach(_ c: GCController) {
        refresh()
        c.extendedGamepad?.buttonA.pressedChangedHandler = { [weak self] _, _, pressed in
            Task { @MainActor in self?.lastButton = pressed ? "A down" : "A up" }
        }
        // The Siri Remote appears as a micro gamepad.
        c.microGamepad?.allowsRotation = true
        c.microGamepad?.reportsAbsoluteDpadValues = true
        c.microGamepad?.buttonA.pressedChangedHandler = { [weak self] _, _, pressed in
            Task { @MainActor in self?.lastButton = pressed ? "remote select down" : "remote select up" }
        }
    }
}

struct ControllersView: View {
    @State private var model = ControllerModel()

    var body: some View {
        List {
            Text("Controllers: \(model.names.joined(separator: ", "))")
            Text("Last: \(model.lastButton)")
        }
        .onAppear { model.start() }
    }
}
