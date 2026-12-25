// swift-tools-version:6.0
// Source layout and shared-core link for the watchOS lab. SwiftPM has no watchOS Swift SDK on Linux (INIX-010 section 6),
// so scripts/watchos-lab/build.py compiles these targets with swiftc directly; `swift package describe` is the offline check.
import PackageDescription

let package = Package(
    name: "watchos-lab",
    platforms: [.watchOS(.v10), .iOS(.v17)],
    dependencies: [.package(path: "../shared-core")],
    targets: [
        .executableTarget(name: "WatchLab", dependencies: [.product(name: "ShareCore", package: "shared-core")]),
        .executableTarget(name: "WatchLabComplication", dependencies: [.product(name: "ShareCore", package: "shared-core")]),
        .executableTarget(name: "WatchLabCompanion", dependencies: [.product(name: "ShareCore", package: "shared-core")]),
    ]
)
