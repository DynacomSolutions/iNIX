import Foundation
import PingProto
import SwiftUI
#if canImport(UIKit)
import QuartzCore
import UIKit
#endif

@main
struct PingApp: App {
    init() {
        let data = (try? PingVersion.message("hello").serializedData()) ?? Data()
        FileHandle.standardError.write(Data("PingApp: started \(data.count) bytes\n".utf8))
        #if canImport(UIKit)
        // 10.INIX-840: what UIKit and the simulator say about the device, for the iPad and iPhone probes of examples/consumer-ci/check.sh (step 15)
        let d = UIDevice.current, e = ProcessInfo.processInfo.environment
        FileHandle.standardError.write(Data("PingApp: idiom \(d.userInterfaceIdiom.rawValue) model \(d.model) localizedModel \(d.localizedModel) systemName \(d.systemName) systemVersion \(d.systemVersion)\n".utf8))
        FileHandle.standardError.write(Data("PingApp: env model \(e["SIMULATOR_MODEL_IDENTIFIER"] ?? "-") mainscreen \(e["SIMULATOR_MAINSCREEN_WIDTH"] ?? "-")x\(e["SIMULATOR_MAINSCREEN_HEIGHT"] ?? "-")\n".utf8))
        #endif
    }

    var body: some Scene {
        WindowGroup {
            Text("Ping \(PingVersion.major).\(PingVersion.minor)")
                #if canImport(UIKit)
                .background(RenderedFrameReporter())
                #endif
        }
    }
}

#if canImport(UIKit)
private struct RenderedFrameReporter: UIViewRepresentable {
    func makeUIView(context: Context) -> RenderedFrameView {
        let view = RenderedFrameView()
        view.backgroundColor = .clear
        view.isOpaque = false
        view.isUserInteractionEnabled = false
        return view
    }

    func updateUIView(_ uiView: RenderedFrameView, context: Context) {}
}

private final class RenderedFrameView: UIView {
    private var displayLink: CADisplayLink?
    private var firstRefresh: CFTimeInterval?
    private var didReport = false

    override func didMoveToWindow() {
        super.didMoveToWindow()
        displayLink?.invalidate()
        displayLink = nil
        firstRefresh = nil
        if window != nil && !didReport {
            setNeedsDisplay()
        }
    }

    override func draw(_ rect: CGRect) {
        guard window != nil, displayLink == nil, !didReport else { return }
        let link = CADisplayLink(target: self, selector: #selector(displayDidRefresh(_:)))
        displayLink = link
        link.add(to: .main, forMode: .common)
    }

    @objc private func displayDidRefresh(_ link: CADisplayLink) {
        guard window?.windowScene?.activationState == .foregroundActive else {
            firstRefresh = nil
            return
        }
        // The first callback can refer to a refresh before draw finished.
        // Wait for a later refresh so the drawing pass can commit.
        guard let firstRefresh else {
            firstRefresh = link.timestamp
            return
        }
        guard link.timestamp > firstRefresh else { return }
        didReport = true
        link.invalidate()
        displayLink = nil
        FileHandle.standardError.write(Data("PingApp: foreground frame rendered\n".utf8))
    }
}
#endif
