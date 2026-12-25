import SwiftUI

// Resource-backed variant: strings, plurals and images come from the compiled bundle.
struct ResourceProbeView: View {
    var body: some View {
        VStack {
            Text("probe.title", bundle: .main)
            Image("Image-Scales")
                .accessibilityLabel(Text("probe.image.label"))
            Text(String(localized: "probe.items \(2)", bundle: .main))
            Color("Colour-SRGB")
        }
    }
}

@main
struct ResourceProbeApp: App {
    var body: some Scene { WindowGroup { ResourceProbeView(); ProbeRoot() } }
}
