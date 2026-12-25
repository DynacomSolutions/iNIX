// 3.INIX-572: `@available` before `#Preview(arguments:)` (PreviewsMacros.SwiftUIViewGroup_1, Xcode 27 SDK): short versions, one platform,
// two attributes, and a deprecation without a version.
import SwiftUI

@available(iOS 26, macOS 27, tvOS 26, watchOS 26, visionOS 26, *)
#Preview("Short versions", arguments: [1]) { n in
    Text("\(n)")
}

@available(iOS 26.1, *)
#Preview("iOS only", arguments: [2]) { n in
    Text("\(n)")
}

@available(iOS 26, *)
@available(macOS 27, *)
#Preview("Two attributes", arguments: [3]) { n in
    Text("\(n)")
}

@available(*, deprecated)
@available(iOS 26, macOS 27, *)
#Preview("Deprecated", arguments: [4]) { n in
    Text("\(n)")
}

@available(iOS 26, macOS 27, *)
#Preview("Labelled", arguments: [5], body: { n in
    Text("\(n)")
})
