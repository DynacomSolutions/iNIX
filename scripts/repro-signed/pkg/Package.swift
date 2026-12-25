// swift-tools-version:6.0
import PackageDescription

let package = Package(
    name: "repro",
    platforms: [.macOS(.v14), .iOS(.v17)],
    products: [.executable(name: "Demo", targets: ["Demo"])],
    targets: [.target(name: "Greeter"), .executableTarget(name: "Demo", dependencies: ["Greeter"])]
)
