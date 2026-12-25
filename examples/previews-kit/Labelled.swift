// 3.INIX-572: the body passed as a labelled `body:` argument instead of a trailing closure (KitViewMacro and SwiftUIView).
import SwiftUI
#if os(iOS) || os(tvOS) || os(visionOS)
import UIKit

#Preview(body: {
    UIView()
})

#Preview("Labelled kit", body: { UILabel() })

#Preview("Labelled kit traits", traits: .sizeThatFitsLayout, body: {
    UIViewController()
})
#elseif os(macOS)
import AppKit

#Preview("Labelled AppKit", body: { NSView() })
#endif

#Preview(body: {
    Text("labelled")
})

#Preview("Labelled SwiftUI", body: { Text("labelled") })

#Preview("Labelled SwiftUI traits", traits: .sizeThatFitsLayout, body: {
    Text("one")
    Text("two")
})
