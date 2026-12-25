// swift-tools-version:6.0
import PackageDescription

// One Linux host plugin executable that serves four macro modules, plus PreviewsMacros.KitViewMacro (3.INIX-556). SwiftPM and the compiler look
// macros up as "<module>.<type>", so every macro type must live in a Swift module with the exact
// name Apple's SDK interfaces use in #externalMacro(module:type:).
let macroDeps: [Target.Dependency] = [
    .product(name: "SwiftSyntax", package: "swift-syntax"),
    .product(name: "SwiftSyntaxMacros", package: "swift-syntax"),
    .product(name: "SwiftSyntaxBuilder", package: "swift-syntax"),
    .product(name: "SwiftDiagnostics", package: "swift-syntax"),
]

let package = Package(
    name: "apple-macros",
    platforms: [.macOS(.v14)],
    products: [.executable(name: "AppleMacrosPlugin", targets: ["AppleMacrosPlugin"])],
    dependencies: [
        // Same pin as examples/macros-plugins (swift-6.4.1-RELEASE, revision 050f1a346fbbac0ca2cfb15a95274f7bd1cf0ccf).
        .package(url: "https://github.com/swiftlang/swift-syntax.git", exact: "604.0.0"),
    ],
    targets: [
        // Unmodified swift-foundation 6.4.1 sources, built with Apple's own FOUNDATION_FRAMEWORK
        // condition so expansions name `Foundation` instead of `FoundationEssentials`.
        .target(
            name: "FoundationMacros",
            dependencies: [
                .product(name: "SwiftSyntax", package: "swift-syntax"),
                .product(name: "SwiftSyntaxMacros", package: "swift-syntax"),
                .product(name: "SwiftSyntaxBuilder", package: "swift-syntax"),
                .product(name: "SwiftDiagnostics", package: "swift-syntax"),
                .product(name: "SwiftIfConfig", package: "swift-syntax"),
                .product(name: "SwiftOperators", package: "swift-syntax"),
                .product(name: "SwiftParser", package: "swift-syntax"),
                .product(name: "SwiftParserDiagnostics", package: "swift-syntax"),
            ],
            exclude: ["LICENSE.md"],
            swiftSettings: [.define("FOUNDATION_FRAMEWORK")]
        ),
        .target(name: "SwiftDataMacros", dependencies: macroDeps),
        .target(name: "TipKitMacros", dependencies: macroDeps + ["FoundationMacros"]),
        .target(name: "AppIntentsMacros", dependencies: macroDeps),
        // 3.INIX-556: only KitViewMacro (UIKit and AppKit #Preview); macro_dispatch.py sends the other PreviewsMacros types to OpenAppleMacros.
        .target(name: "PreviewsMacros", dependencies: macroDeps + [.product(name: "SwiftBasicFormat", package: "swift-syntax")]),
        .executableTarget(
            name: "AppleMacrosPlugin",
            dependencies: ["FoundationMacros", "SwiftDataMacros", "TipKitMacros", "AppIntentsMacros", "PreviewsMacros",
                           .product(name: "SwiftCompilerPlugin", package: "swift-syntax")]
        ),
    ]
)
