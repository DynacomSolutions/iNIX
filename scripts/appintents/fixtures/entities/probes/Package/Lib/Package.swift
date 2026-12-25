// swift-tools-version: 6.0
import PackageDescription

let package = Package(
    name: "EntLib",
    platforms: [.iOS(.v17)],
    products: [.library(name: "EntLib", targets: ["EntLib"])],
    targets: [.target(name: "EntLib")]
)
