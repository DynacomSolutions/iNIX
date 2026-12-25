// swift-tools-version:6.0
import PackageDescription

// A system library target needs a hand-written module.modulemap; this one has none.
let package = Package(
    name: "SystemLibNoModuleMap",
    platforms: [.iOS(.v17)],
    targets: [.systemLibrary(name: "SysLib")]
)
