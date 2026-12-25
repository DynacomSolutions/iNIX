// 3.INIX-572: SwiftUI `#Preview(arguments:)` (PreviewsMacros.SwiftUIViewGroup_1, an Xcode 27 SDK overload, iOS 26.0 and later).
import SwiftUI

#Preview("Arguments", arguments: [1, 2, 3]) { n in
    Text("\(n)")
}

#Preview("Arguments and traits", traits: .sizeThatFitsLayout, arguments: ["a", "b"]) { s in
    let t = s.uppercased()
    // a comment in the body
    Text(t)
    Text(s)
}

@available(iOS 26.0, macOS 26.0, tvOS 26.0, visionOS 26.0, watchOS 26.0, *)
#Preview(arguments: [true, false]) { b in Text(b ? "yes" : "no") }

#Preview("Labelled arguments", arguments: [1], body: { n in
    Text("\(n)")
})
