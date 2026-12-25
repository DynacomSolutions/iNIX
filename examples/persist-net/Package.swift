// swift-tools-version:6.0
import PackageDescription

// Host-runnable logic only (swift test on Linux). The Apple-framework probes in probes/ are built by scripts/persist-net/run.py.
let package = Package(
    name: "persist-net",
    platforms: [.macOS(.v14), .iOS(.v17), .tvOS(.v17)],
    products: [.library(name: "PersistNetCore", targets: ["PersistNetCore"])],
    targets: [
        .target(name: "PersistNetCore"),
        .testTarget(name: "PersistNetCoreTests", dependencies: ["PersistNetCore"]),
    ]
)
