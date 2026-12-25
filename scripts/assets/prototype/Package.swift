// swift-tools-version: 6.0
import PackageDescription

// Prototype driver: .xcassets -> Assets.car with xtool-org/AssetKit (MIT), pinned by revision (4.INIX-018).
let package = Package(
    name: "assetkit-compile",
    platforms: [.macOS(.v13)],
    dependencies: [.package(url: "https://github.com/xtool-org/AssetKit", revision: "e763558b55fcbb5a443b1d7b2c6f0972d8bd14f7")],
    targets: [.executableTarget(name: "assetkit-compile", dependencies: [.product(name: "AssetKit", package: "AssetKit")])]
)
