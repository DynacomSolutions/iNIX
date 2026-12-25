import SwiftUI

// Host for watchOS, which has neither UIKit nor AppKit: a SwiftUI app that stays running, so a hosted test run (libXCTestBundleInject) can load the bundles (2.INIX-524).
@main
struct Host: App {
    var body: some Scene {
        WindowGroup { Text("xctest host") }
    }
}
