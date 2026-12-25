# xctest-probe (INIX-128)

Sources for test bundles that `scripts/xctest/run.py` cross-builds on Linux against the Xcode 27.0 platform developer frameworks.
Compile and link only: nothing here runs, because XCTest needs an Apple platform. The host app is the 025 UIKit or AppKit probe (`examples/ui-probes`); watchOS has neither, so its host is `Host/Host.swift`.

| File | Bundle | Links |
|---|---|---|
| `Tests/UnitTests.swift` | `UnitTests.xctest` | XCTest |
| `Tests/SwiftTestingTests.swift` | `SwiftTests.xctest` | Testing |
| `Tests/UITests.swift` | `UITests.xctest` | XCTest, XCUIAutomation (`XCUIVoiceOverService`, accessibility audit) |
| `Host/Host.swift` | host app on watchOS | SwiftUI |
| `neg/` | not built into bundles | negative compile tests |
