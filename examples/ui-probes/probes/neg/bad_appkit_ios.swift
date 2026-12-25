import AppKit
// AppKit does not exist on iOS: building this for iOS must fail.
func makeField() -> NSTextField { NSTextField(labelWithString: "x") }
