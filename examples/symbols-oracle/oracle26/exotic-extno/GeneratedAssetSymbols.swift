import Foundation
#if canImport(DeveloperToolsSupport)
import DeveloperToolsSupport
#endif

#if SWIFT_PACKAGE
private let resourceBundle = Foundation.Bundle.module
#else
private class ResourceBundleClass {}
private let resourceBundle = Foundation.Bundle(for: ResourceBundleClass.self)
#endif

// MARK: - Color Symbols -

@available(iOS 17.0, macOS 14.0, tvOS 17.0, watchOS 10.0, *)
extension DeveloperToolsSupport.ColorResource {

}

// MARK: - Image Symbols -

@available(iOS 17.0, macOS 14.0, tvOS 17.0, watchOS 10.0, *)
extension DeveloperToolsSupport.ImageResource {

    /// The "Éa" asset catalog image resource.
    static let éa = DeveloperToolsSupport.ImageResource(name: "Éa", bundle: resourceBundle)

    /// The "Ê" asset catalog image resource.
    static let Ê = DeveloperToolsSupport.ImageResource(name: "Ê", bundle: resourceBundle)

    /// The "Ünder" asset catalog image resource.
    static let ünder = DeveloperToolsSupport.ImageResource(name: "Ünder", bundle: resourceBundle)

    /// The "emoji😀" asset catalog image resource.
    static let emoji = DeveloperToolsSupport.ImageResource(name: "emoji😀", bundle: resourceBundle)

    /// The "é" asset catalog image resource.
    static let é = DeveloperToolsSupport.ImageResource(name: "é", bundle: resourceBundle)

    /// The "éx" asset catalog image resource.
    static let éx = DeveloperToolsSupport.ImageResource(name: "éx", bundle: resourceBundle)

    /// The "ñandú" asset catalog image resource.
    static let ñandú = DeveloperToolsSupport.ImageResource(name: "ñandú", bundle: resourceBundle)

    /// The "ß" asset catalog image resource.
    static let ß = DeveloperToolsSupport.ImageResource(name: "ß", bundle: resourceBundle)

    /// The "日本" asset catalog image resource.
    static let 日本 = DeveloperToolsSupport.ImageResource(name: "日本", bundle: resourceBundle)

}

