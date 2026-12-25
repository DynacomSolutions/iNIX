// swift-tools-version:6.0
import CompilerPluginSupport
import PackageDescription

// PROBES=1 adds one target per proprietary Apple macro module, built one at a time with --target.
let probes = ["ProbeSwiftData", "ProbeTipKit", "ProbeAppIntents", "ProbeFoundation", "ProbeFoundationModels", "ProbeSwiftMacros"]
let probeTargets: [Target] = Context.environment["PROBES"] != nil ? probes.map { .target(name: $0) } : []

let package = Package(
    name: "macros-plugins",
    platforms: [.macOS(.v14), .iOS(.v17)],
    products: [.library(name: "AppUI", targets: ["AppUI"])],
    dependencies: [
        .package(url: "https://github.com/swiftlang/swift-syntax.git", exact: "604.0.0"),
    ],
    targets: [
        // Host (Linux ELF) compiler plugin built with swift-syntax.
        .macro(
            name: "MacroImpl",
            dependencies: [
                .product(name: "SwiftSyntaxMacros", package: "swift-syntax"),
                .product(name: "SwiftCompilerPlugin", package: "swift-syntax"),
            ]
        ),
        // Apple target library declaring the macros.
        .target(name: "MacrosLib", dependencies: ["MacroImpl"]),
        // Host tool run by the build tool plugin.
        .executableTarget(name: "Codegen"),
        .plugin(name: "CodegenPlugin", capability: .buildTool(), dependencies: ["Codegen"]),
        .plugin(
            name: "HostInfoPlugin",
            capability: .command(intent: .custom(verb: "host-info", description: "Report the plugin host")),
            dependencies: ["Codegen"]
        ),
        .target(name: "AppCore", dependencies: ["MacrosLib"], plugins: ["CodegenPlugin"]),
        .target(name: "AppUI", dependencies: ["AppCore"]),
    ] + probeTargets
)
