// swift-tools-version:6.0
import PackageDescription

// 3.INIX-078 fixture: ResApp has one resource each for actool (Assets.xcassets), xcstringstool (Localizable.xcstrings) and ibtool (BadgeView.xib).
let package = Package(
    name: "swiftpm-resources",
    defaultLocalization: "en",
    platforms: [.macOS(.v14), .iOS(.v17)],
    products: [.executable(name: "ResApp", targets: ["ResApp"]), .executable(name: "Plain", targets: ["Plain"])],
    targets: [
        // No resources: the native backend builds it for macOS, where SwiftPM runs `codesign` (debug entitlements).
        .executableTarget(name: "Plain"),
        .executableTarget(name: "ResApp", resources: [.process("Resources")]),
    ]
)
