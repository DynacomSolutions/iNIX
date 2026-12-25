// swift-tools-version:6.0
import PackageDescription

// SwiftPM has no bridging header setting: the only route is an unsafe flag on a Swift-only target (root packages only).
let package = Package(
    name: "BridgingInPackage",
    platforms: [.iOS(.v17)],
    products: [.library(name: "BridgedSwift", targets: ["BridgedSwift"])],
    targets: [
        .target(name: "LegacyObjC"),
        .target(
            name: "BridgedSwift",
            dependencies: ["LegacyObjC"],
            swiftSettings: [.unsafeFlags(["-import-objc-header", "Sources/BridgedSwift/Bridge.h"])]
        ),
    ]
)
