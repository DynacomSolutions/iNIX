// 3.INIX-572: `@available` before `#Preview`. Apple's SwiftUIViewGroup_1 text wraps the call in `if #available(...)` for an
// `@available(iOS 26.0, ...)` attribute; these shapes show when it does, for each PreviewsMacros type, and how it writes the versions.
import SwiftUI
#if canImport(UIKit)
import UIKit
#else
import AppKit
#endif

@available(iOS 18, macOS 15, tvOS 18, watchOS 11, visionOS 2, *)
#Preview("SwiftUI above the floor") {
    Text("a")
}

@available(iOS 18.0, *)
#Preview("SwiftUI, iOS only") {
    Text("b")
}

@available(iOS 18, *)
@available(macOS 15, *)
#Preview("SwiftUI, two attributes") {
    Text("c")
}

@available(*, deprecated)
#Preview("SwiftUI, deprecated") {
    Text("d")
}

@available(iOS 18, macOS 15, tvOS 18, visionOS 2, *)
#Preview("SwiftUI labelled above the floor", body: {
    Text("e")
})

#if canImport(UIKit) && !os(watchOS)
@available(iOS 18, tvOS 18, visionOS 2, *)
#Preview("UIKit above the floor") {
    UIView()
}
#elseif os(macOS)
@available(macOS 15, *)
#Preview("AppKit above the floor") {
    NSView()
}
#endif
