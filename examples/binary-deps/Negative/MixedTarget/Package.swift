// swift-tools-version:6.0
import PackageDescription

// One target holding Swift and Objective-C sources: SwiftPM rejects it.
let package = Package(
    name: "MixedTarget",
    platforms: [.iOS(.v17)],
    targets: [.target(name: "Mixed")]
)
