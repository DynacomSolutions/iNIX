import CompanionLink
import ShareCore
import SwiftUI

/// The watch app. It is installed from the iPhone app's Watch/ folder; with WKRunsIndependentlyOfCompanionApp it also runs without the iPhone.
@main
struct CompanionWatchApp: App {
    var body: some Scene {
        WindowGroup { WatchRoot() }
    }
}

struct WatchRoot: View {
    @State private var log = "idle"
    @State private var sequence = 0
    private let link = SessionLink()

    var body: some View {
        List {
            Text(log).font(.footnote)
            ForEach(CompanionChannel.allCases, id: \.rawValue) { channel in
                Button(channel.rawValue) { send(channel) }
            }
        }
        .onAppear {
            link.onMessage = { m, c in Task { @MainActor in log = "\(c.rawValue) \(m.kind.rawValue) #\(m.sequence)" } }
            link.onError = { NSLog("INIX-WC error %@", String(describing: $0)) }
            _ = link.activate()
            // `-inix-autosend` (a launch argument): send over every channel a few times, so two simulators show traffic without a tap (8.INIX-424).
            if ProcessInfo.processInfo.arguments.contains("-inix-autosend") {
                Task { @MainActor in
                    for _ in 0..<6 {
                        try? await Task.sleep(nanoseconds: 6_000_000_000)
                        for channel in CompanionChannel.allCases { send(channel) }
                    }
                }
            }
        }
    }

    private func send(_ channel: CompanionChannel) {
        sequence += 1
        do {
            let m = try CompanionMessage(kind: .state, id: "watch", sequence: sequence, body: channel.rawValue)
            let file = FileManager.default.temporaryDirectory.appendingPathComponent("watch-\(sequence).txt")
            if channel == .file { try Data(m.body.utf8).write(to: file) }
            try link.send(m, over: channel, file: channel == .file ? file : nil)
        } catch { log = "\(error)" }
    }
}
