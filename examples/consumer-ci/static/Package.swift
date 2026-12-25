// swift-tools-version:6.0
// 10.INIX-798: a static library product, as swift-rs builds the Swift packages of a Tauri iOS app; examples/consumer-ci/check.sh step 1 builds it.
import PackageDescription

let package = Package(
    name: "consumer-static",
    platforms: [.iOS(.v16), .macOS(.v13)],
    products: [.library(name: "StaticKit", type: .static, targets: ["StaticKit"])],
    targets: [.target(name: "StaticKit")]
)
