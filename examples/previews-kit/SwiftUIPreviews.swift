// 3.INIX-572: SwiftUI `#Preview` shapes (PreviewsMacros.SwiftUIView). The Mac oracle and the Linux plugin expand this same file on every platform.
import SwiftUI

#Preview {
    Text("plain")
}

#Preview("Named") {
    Text("named")
}

@available(iOS 17, macOS 14, tvOS 17, watchOS 10, visionOS 1, *)
#Preview("Available") {
    Text("available")
}

#Preview(traits: .sizeThatFitsLayout) {
    Text("traits")
}

#Preview("Two traits", traits: .sizeThatFitsLayout, .fixedLayout(width: 100, height: 50)) {
    Text("two traits")
}

#Preview("Several views") {
    Text("one")
    Text("two")
    // a comment inside the body
    VStack { Text("nested") }
}

#Preview("Statements") {
    let title = "statements"
    Text(title)
}

#Preview("Quote \" and \\ in name") { Text("q") }

struct Holder {
    #Preview("In a type") {
        Text("in a type")
    }
}

func previews() {
    #Preview("In a function") {
        Text("in a function")
    }
}
