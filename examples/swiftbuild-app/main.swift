import Foundation
#if canImport(DeveloperToolsSupport)
import DeveloperToolsSupport
#endif

// 3.INIX-121 fixture: an iOS app target (built from a hand-written PIF, not a package) so that Swift Build runs its CodeSign task on an `.app` bundle.
// Uses the generated symbols like examples/swiftpm-resources, so a build also proves the 3.INIX-078 resource stand-ins.
if #available(iOS 17, *) {
    let colour: ColorResource = .brand
    let image: ImageResource = .logo
    let greeting = LocalizedStringResource.greeting
    print(Bundle.main.bundleURL.lastPathComponent, String(describing: colour), String(describing: image), greeting.key)
}

// 3.INIX-150: links libswift_Concurrency.dylib, which swift-stdlib-tool embeds when asked to back-deploy concurrency.
print(await Task { 42 }.value)
