import Foundation
#if canImport(DeveloperToolsSupport)
import DeveloperToolsSupport
#endif

// Uses the generated symbols (GeneratedAssetSymbols.swift, GeneratedStringSymbols_Localizable.swift: Xcode writes the default table's keys straight into LocalizedStringResource) so a build proves they compile.
if #available(macOS 14, iOS 17, *) {
    let colour: ColorResource = .brand
    let image: ImageResource = .logo
    let greeting = LocalizedStringResource.greeting
    print(Bundle.module.bundleURL.lastPathComponent, String(describing: colour), String(describing: image), greeting.key)
}
