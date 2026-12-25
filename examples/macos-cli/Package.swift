// swift-tools-version:6.0
import PackageDescription

// Native macOS command-line tool: Swift main calling C, Objective-C, C++ (Swift C++ interoperability) and the shared-core library.
// ArgumentParser is deliberately not used: the row does not ask for it and the build must work offline (see docs/research/inix-033-macos-cli.md).
let package = Package(
    name: "macos-cli",
    platforms: [.macOS(.v14)],
    products: [.executable(name: "inix-macos-cli", targets: ["inix-macos-cli"])],
    dependencies: [.package(path: "../shared-core")],
    targets: [
        .target(name: "CCore"),
        .target(name: "ObjCKit", cSettings: [.unsafeFlags(["-fobjc-arc"])]),
        .target(name: "CxxKit"),
        .executableTarget(
            name: "inix-macos-cli",
            dependencies: ["CCore", "ObjCKit", "CxxKit", .product(name: "ShareCore", package: "shared-core")],
            swiftSettings: [.interoperabilityMode(.Cxx)]
        ),
    ],
    cxxLanguageStandard: .cxx17
)
