// swift-tools-version:6.0
import PackageDescription

// Host-runnable logic only (swift test on Linux). The UI probes in probes/ are built by scripts/ui-probes/run.py.
let package = Package(
    name: "ui-probes",
    platforms: [.macOS(.v14), .iOS(.v17), .tvOS(.v17)],
    products: [.library(name: "UIProbesCore", targets: ["UIProbesCore"])],
    targets: [
        .target(name: "UIProbesCore"),
        .testTarget(name: "UIProbesCoreTests", dependencies: ["UIProbesCore"]),
    ]
)
