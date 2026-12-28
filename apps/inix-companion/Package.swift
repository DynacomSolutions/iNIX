// swift-tools-version: 5.9
import PackageDescription

let package = Package(
    name: "InixCompanion",
    platforms: [
        .iOS(.v17),
        .macOS(.v14),
    ],
    // The iOS apps have dedicated SDK, native library and packaging steps in
    // scripts/ios-companion. SwiftPM exercises the same core and drivers on a host.
    products: [
        .library(
            name: "InixCompanionCore",
            targets: ["InixCompanionCore"]
        ),
    ],
    targets: [
        .target(
            name: "CCompanion",
            path: "Sources/CCompanion",
            linkerSettings: [.linkedLibrary("ssl"), .linkedLibrary("crypto"), .linkedLibrary("z")]
        ),
        .target(
            name: "InixCompanionLive",
            dependencies: ["CCompanion", "InixCompanionCore"],
            path: "Sources/InixCompanionLive"
        ),
        .target(
            name: "InixCompanionCore",
            path: "Sources/InixCompanionCore"
        ),
        .testTarget(
            name: "InixCompanionCoreTests",
            dependencies: ["InixCompanionCore", "InixCompanionLive"],
            path: "Tests/InixCompanionCoreTests"
        ),
    ]
)
