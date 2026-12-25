// swift-tools-version:6.0
// Source layout for the iOS and watchOS companion lab (INIX-036). SwiftPM has no watchOS Swift SDK on Linux (INIX-010 section 6),
// so scripts/watch-companion/build.py compiles these targets with swiftc directly; `swift package describe` is the offline check.
// The message codec is in ../shared-core (CompanionMessage) and has portable Linux unit tests: `swift test` in ../shared-core.
import PackageDescription

let package = Package(
    name: "watch-companion",
    platforms: [.watchOS(.v10), .iOS(.v17)],
    dependencies: [.package(path: "../shared-core")],
    targets: [
        .target(name: "CompanionLink", dependencies: [.product(name: "ShareCore", package: "shared-core")]),
        .executableTarget(name: "CompanionWatch", dependencies: ["CompanionLink"]),
        .executableTarget(name: "CompanionPhone", dependencies: ["CompanionLink"]),
    ]
)
