// swift-tools-version:6.0
// 10.INIX-741: the sample consumer of .github/actions/setup (docs/consumer-ci.md). Shaped like auralos' AuralOSMemberHost (iOS 16 simulator product)
// and a macOS command line tool; .github/workflows/consumer-setup.yml builds it on the org pool.
import PackageDescription

let package = Package(
    name: "consumer-ci",
    platforms: [.iOS(.v16), .macOS(.v13)],
    products: [
        .library(name: "ConsumerKit", targets: ["ConsumerKit"]),
        .executable(name: "ConsumerHost", targets: ["ConsumerHost"]),
        // 10.INIX-778: a SwiftUI iPhone app, packed into ConsumerApp.app by check.sh and started with sim-launch
        .executable(name: "ConsumerApp", targets: ["ConsumerApp"]),
    ],
    targets: [
        .target(name: "ConsumerKit"),
        .executableTarget(name: "ConsumerHost", dependencies: ["ConsumerKit"]),
        .executableTarget(name: "ConsumerApp", dependencies: ["ConsumerKit"]),
        // 10.INIX-761: run in the iOS simulator runtime under dxrun (check.sh, sim-xctest)
        .testTarget(name: "ConsumerKitTests", dependencies: ["ConsumerKit"]),
    ]
)
