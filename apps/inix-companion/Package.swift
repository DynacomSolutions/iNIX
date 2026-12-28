// swift-tools-version: 5.9
import PackageDescription

let package = Package(
    name: "InixCompanion",
    platforms: [
        .iOS(.v17),
        .macOS(.v14),
    ],
    products: [
        .library(
            name: "InixCompanionCore",
            targets: ["InixCompanionCore"]
        ),
    ],
    targets: [
        .target(
            name: "InixCompanionCore",
            path: "Sources/InixCompanionCore"
        ),
        .testTarget(
            name: "InixCompanionCoreTests",
            dependencies: ["InixCompanionCore"],
            path: "Tests/InixCompanionCoreTests"
        ),
    ]
)
