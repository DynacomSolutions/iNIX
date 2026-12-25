import AppKit

// AppKit programmatic probes for macOS. Compile-only: nothing here has run.

final class ProbeViewController: NSViewController {
    let label = NSTextField(labelWithString: "Counter")
    let button = NSButton(title: "Add", target: nil, action: nil)

    override func loadView() {
        let stack = NSStackView(views: [label, button])
        stack.orientation = .vertical
        stack.userInterfaceLayoutDirection = .rightToLeft
        view = stack
        // probe: appkit-a11y
        label.setAccessibilityLabel("Counter")
        label.setAccessibilityRole(.staticText)
        button.setAccessibilityHelp("Increases the counter")
        button.setAccessibilityRole(.button)
        button.setAccessibilityCustomActions([NSAccessibilityCustomAction(name: "Reset") { true }])
        stack.setAccessibilityCustomRotors([
            NSAccessibilityCustomRotor(label: "Headings", itemSearchDelegate: RotorDelegate())
        ])
        label.font = NSFont.preferredFont(forTextStyle: .body)
    }

    var motionAllowed: Bool { !NSWorkspace.shared.accessibilityDisplayShouldReduceMotion }
    var isRTL: Bool { view.userInterfaceLayoutDirection == .rightToLeft }
    var voiceOver: Bool { NSWorkspace.shared.isVoiceOverEnabled }
    var itemsText: String { String(format: NSLocalizedString("probe.items %lld", comment: ""), 3) }
}

final class RotorDelegate: NSObject, NSAccessibilityCustomRotorItemSearchDelegate {
    func rotor(_ rotor: NSAccessibilityCustomRotor, resultFor searchParameters: NSAccessibilityCustomRotor.SearchParameters) -> NSAccessibilityCustomRotor.ItemResult? { nil }
}
