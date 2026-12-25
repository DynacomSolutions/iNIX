// 3.INIX-572: SwiftUI `#Preview` with `@Previewable` state (PreviewsMacros.SwiftUIView and PreviewableMacro).
import SwiftUI

#Preview("Previewable") {
    @Previewable @State var count = 0
    Text("\(count)")
}

#Preview("Two previewables", traits: .sizeThatFitsLayout) {
    @Previewable @State var name = "x"
    @Previewable @State var on = false
    VStack {
        TextField("Name", text: $name)
        Toggle("On", isOn: $on)
    }
}

#Preview {
    @Previewable @State var count = 1
    let doubled = count * 2
    // a comment after the state
    Text("\(doubled)")
    Text("second")
}

#Preview("Labelled previewable", body: {
    @Previewable @State var on = true
    Toggle("On", isOn: $on)
})

#Preview("Single line previewable") { @Previewable @State var n = 3; Text("\(n)") }
