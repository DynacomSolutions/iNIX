// swift-tools-version:6.0
import PackageDescription

// Minimal executable for the INIX-079 LC_BUILD_VERSION matrix; no dependencies, so it builds offline.
let package = Package(
    name: "sdk-floor-fixture",
    platforms: [.macOS(.v14), .iOS(.v17), .tvOS(.v17)],
    targets: [.executableTarget(name: "App")]
)
