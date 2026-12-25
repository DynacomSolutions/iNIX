// 10.INIX-742, 10.INIX-743: the sample consumer's Xcode project (ConsumerHostApp.xcodeproj), shaped like auralos' AuralOSAgentHostApp: a SwiftUI app
// that links a product of the local package (ConsumerKit), an asset catalog, a privacy manifest and an app-hosted XCTest target. check.sh runs
// `inix-xcodebuild ... test` (the tests run inside this app in the iOS simulator runtime) and `inix-xcodebuild ... archive` on it.
import ConsumerKit
import Foundation
import SwiftUI

/// Read by ConsumerHostAppTests through `@testable import ConsumerHostApp`: the test bundle links against this app (BUNDLE_LOADER), so the
/// symbol resolves only when the tests run inside it.
enum HostMarker {
    static let name = "ConsumerHostApp"
    static func line() -> String { "\(name): \(ConsumerKit.greeting("host"))" }
}

@main
struct ConsumerHostApplication: App {
    init() {
        FileHandle.standardError.write(Data("\(HostMarker.line())\n".utf8))
    }

    var body: some Scene {
        WindowGroup {
            Text("iNIX consumer host app")
        }
    }
}
