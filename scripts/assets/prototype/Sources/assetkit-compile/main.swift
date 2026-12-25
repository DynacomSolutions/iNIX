import AssetKit
import Foundation

// usage: assetkit-compile CATALOG.xcassets OUTDIR [DEPLOYMENT_TARGET]
let a = CommandLine.arguments
guard a.count >= 3 else { FileHandle.standardError.write(Data("usage: assetkit-compile CATALOG OUTDIR [TARGET]\n".utf8)); exit(2) }
let out = URL(fileURLWithPath: a[2], isDirectory: true)
try FileManager.default.createDirectory(at: out, withIntermediateDirectories: true)
let result = try await XCAssetCompiler(deploymentTarget: a.count > 3 ? a[3] : "17.0").compile(catalog: URL(fileURLWithPath: a[1], isDirectory: true))
try result.carData.write(to: out.appendingPathComponent("Assets.car"))
if let b = result.appIconBundle {
    for f in b.looseFiles { try f.data.write(to: out.appendingPathComponent(f.name)) }
    print("appIcon infoPlistAdditions: \(b.infoPlistAdditions)")
}
