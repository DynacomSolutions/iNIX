// swift-tools-version: 6.0
import PackageDescription

let package = Package(
    name: "iNIXSwiftAppProbes",
    platforms: [
        .iOS(.v17),
        .tvOS(.v17),
        .macOS(.v12),
    ],
    products: [
        .executable(name: "ios-probe", targets: ["IOSProbe"]),
        .executable(name: "tvos-probe", targets: ["TVOSProbe"]),
        .executable(name: "macos-probe", targets: ["MacOSProbe"]),
    ],
    targets: [
        .executableTarget(name: "IOSProbe", path: "ios"),
        .executableTarget(name: "TVOSProbe", path: "tvos"),
        .executableTarget(name: "MacOSProbe", path: "macos"),
    ]
)
