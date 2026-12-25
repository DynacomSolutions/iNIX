// swift-tools-version:6.0
import PackageDescription

// Swift calling C, Objective-C (custom module map) and C++ (Swift C++ interoperability).
let package = Package(
    name: "MixedLang",
    platforms: [.macOS(.v14), .iOS(.v17)],
    products: [.executable(name: "mixed-cli", targets: ["mixed-cli"])],
    targets: [
        .target(name: "CCore"),
        // Sources/ObjCKit/include/module.modulemap is a hand-written module map; SwiftPM uses it instead of generating one.
        .target(name: "ObjCKit", cSettings: [.unsafeFlags(["-fobjc-arc"])]),
        .target(name: "CxxKit"),
        .target(
            name: "MixedSwift",
            dependencies: ["CCore", "ObjCKit", "CxxKit"],
            swiftSettings: [.interoperabilityMode(.Cxx)]
        ),
        // A client of a module that imports C++ headers must enable C++ interoperability as well.
        .executableTarget(name: "mixed-cli", dependencies: ["MixedSwift"], swiftSettings: [.interoperabilityMode(.Cxx)]),
    ],
    cxxLanguageStandard: .cxx17
)
