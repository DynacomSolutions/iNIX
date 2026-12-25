// swift-tools-version:6.0
import PackageDescription

// 2.INIX-395/412 copy of examples/apple-macros (same sources, including the App Intents schema macros of Schemas.swift, which need the plugin rebuilt by 2.INIX-412).
// Uses Apple's SwiftData, TipKit, AppIntents and Foundation macros through the Linux plugin in
// scripts/apple-macros. Build with scripts/apple-macros/build-fixture.sh, which passes
// -load-plugin-executable for the plugin binary.
let package = Package(
    name: "apple-macros-fixture",
    platforms: [.iOS("26.0"), .macOS("26.0")],
    targets: [
        .target(name: "AppleMacrosFixture", resources: [.copy("Resources/note.txt")]),
        // Weak __isPlatformVersionAtLeast stand-in: the Linux toolchain has no Darwin compiler-rt (see 3.INIX-028).
        .target(name: "CompilerRTShim"),
        .executableTarget(name: "FixtureApp", dependencies: ["AppleMacrosFixture", "CompilerRTShim"]),
    ]
)
