// swift-tools-version:6.0
import PackageDescription

// Optional custom define: SAMPLE_FLAG=1 swift build ...
let flag = Context.environment["SAMPLE_FLAG"] != nil

let package = Package(
    name: "swiftpm-sample",
    defaultLocalization: "en",
    platforms: [.macOS(.v14), .iOS(.v17)],
    products: [.executable(name: "SampleCLI", targets: ["SampleCLI"])],
    dependencies: [
        .package(path: "Packages/LocalDep"),
        .package(url: "https://github.com/apple/swift-argument-parser.git", exact: "1.5.0"),
    ],
    targets: [
        .target(name: "CShim", cSettings: [.define("CSHIM_CUSTOM", to: "1")]),
        .target(
            name: "SampleCore",
            dependencies: ["CShim", .product(name: "LocalDep", package: "LocalDep")],
            resources: [.process("Resources")],
            swiftSettings: flag ? [.define("SAMPLE_FLAG")] : []
        ),
        .executableTarget(
            name: "SampleCLI",
            dependencies: ["SampleCore", .product(name: "ArgumentParser", package: "swift-argument-parser")]
        ),
    ]
)
