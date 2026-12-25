// 10.INIX-778: a small SwiftUI iPhone app that check.sh packs into ConsumerApp.app (app/Info.plist) and starts with sim-launch: it must start,
// still run 5 s after its first line, and be terminated. Its first line goes to stderr (unbuffered), so the caller sees it before the
// terminate; check.sh passes it as sim-launch --wait-for, so a slow start under qemu is not killed early (10.INIX-779).
// With CONSUMER_APP_EXIT=1 in its environment (sim-launch passes SIMCTL_CHILD_CONSUMER_APP_EXIT=1 on) it exits at once with code 3, so
// check.sh can see sim-launch report an app that does not stay up.
import ConsumerKit
import Foundation
import SwiftUI

@main
struct ConsumerApp: App {
    init() {
        FileHandle.standardError.write(Data("ConsumerApp: started, \(ConsumerKit.greeting("app"))\n".utf8))
        if ProcessInfo.processInfo.environment["CONSUMER_APP_EXIT"] == "1" { exit(3) }
    }

    var body: some Scene {
        WindowGroup {
            Text("iNIX consumer app")
        }
    }
}
