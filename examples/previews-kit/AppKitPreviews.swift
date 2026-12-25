// 3.INIX-556: AppKit `#Preview` shapes (PreviewsMacros.KitViewMacro). The Mac oracle and the Linux plugin expand this same file.
import AppKit

#Preview {
    NSView()
}

#Preview("Named view") {
    NSTextField(labelWithString: "named")
}

#Preview("Controller") {
    NSViewController()
}

@available(macOS 14, *)
#Preview("Available controller") {
    NSViewController()
}

#Preview("Fixed layout", traits: .fixedLayout(width: 200, height: 100)) {
    let view = NSView()
    view.wantsLayer = true
    return view
}
