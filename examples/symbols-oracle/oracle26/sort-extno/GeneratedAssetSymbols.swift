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

    /// The "-d" asset catalog color resource.
    static let d = DeveloperToolsSupport.ColorResource(name: "-d", bundle: resourceBundle)

    /// The "0" asset catalog color resource.
    static let _0 = DeveloperToolsSupport.ColorResource(name: "0", bundle: resourceBundle)

    /// The "9" asset catalog color resource.
    static let _9 = DeveloperToolsSupport.ColorResource(name: "9", bundle: resourceBundle)

    /// The "A1" asset catalog color resource.
    static let A_1 = DeveloperToolsSupport.ColorResource(name: "A1", bundle: resourceBundle)

    /// The "AB" asset catalog color resource.
    static let AB = DeveloperToolsSupport.ColorResource(name: "AB", bundle: resourceBundle)

    /// The "B" asset catalog color resource.
    static let B = DeveloperToolsSupport.ColorResource(name: "B", bundle: resourceBundle)

    /// The "Under" asset catalog color resource.
    static let under = DeveloperToolsSupport.ColorResource(name: "Under", bundle: resourceBundle)

    /// The "Z" asset catalog color resource.
    static let Z = DeveloperToolsSupport.ColorResource(name: "Z", bundle: resourceBundle)

    /// The "_u" asset catalog color resource.
    static let u = DeveloperToolsSupport.ColorResource(name: "_u", bundle: resourceBundle)

    /// The "a" asset catalog color resource.
    static let a = DeveloperToolsSupport.ColorResource(name: "a", bundle: resourceBundle)

    /// The "a b" asset catalog color resource.
    static let aB = DeveloperToolsSupport.ColorResource(name: "a b", bundle: resourceBundle)

    #warning("The \"a-b\" color asset name resolves to the symbol \"aB\" which already exists. Try renaming the asset.")

    #warning("The \"a.b\" color asset name resolves to the symbol \"aB\" which already exists. Try renaming the asset.")

    /// The "a10" asset catalog color resource.
    static let a10 = DeveloperToolsSupport.ColorResource(name: "a10", bundle: resourceBundle)

    /// The "a2" asset catalog color resource.
    static let a2 = DeveloperToolsSupport.ColorResource(name: "a2", bundle: resourceBundle)

    #warning("The \"a_b\" color asset name resolves to the symbol \"aB\" which already exists. Try renaming the asset.")

    /// The "e" asset catalog color resource.
    static let e = DeveloperToolsSupport.ColorResource(name: "e", bundle: resourceBundle)

    /// The "f" asset catalog color resource.
    static let f = DeveloperToolsSupport.ColorResource(name: "f", bundle: resourceBundle)

}

// MARK: - Image Symbols -

@available(iOS 17.0, macOS 14.0, tvOS 17.0, watchOS 10.0, *)
extension DeveloperToolsSupport.ImageResource {

    /// The "-d" asset catalog image resource.
    static let d = DeveloperToolsSupport.ImageResource(name: "-d", bundle: resourceBundle)

    /// The "0" asset catalog image resource.
    static let _0 = DeveloperToolsSupport.ImageResource(name: "0", bundle: resourceBundle)

    /// The "9" asset catalog image resource.
    static let _9 = DeveloperToolsSupport.ImageResource(name: "9", bundle: resourceBundle)

    /// The "A1" asset catalog image resource.
    static let A_1 = DeveloperToolsSupport.ImageResource(name: "A1", bundle: resourceBundle)

    /// The "AB" asset catalog image resource.
    static let AB = DeveloperToolsSupport.ImageResource(name: "AB", bundle: resourceBundle)

    /// The "B" asset catalog image resource.
    static let B = DeveloperToolsSupport.ImageResource(name: "B", bundle: resourceBundle)

    /// The "Under" asset catalog image resource.
    static let under = DeveloperToolsSupport.ImageResource(name: "Under", bundle: resourceBundle)

    /// The "Z" asset catalog image resource.
    static let Z = DeveloperToolsSupport.ImageResource(name: "Z", bundle: resourceBundle)

    /// The "_u" asset catalog image resource.
    static let u = DeveloperToolsSupport.ImageResource(name: "_u", bundle: resourceBundle)

    /// The "a" asset catalog image resource.
    static let a = DeveloperToolsSupport.ImageResource(name: "a", bundle: resourceBundle)

    /// The "a b" asset catalog image resource.
    static let aB = DeveloperToolsSupport.ImageResource(name: "a b", bundle: resourceBundle)

    #warning("The \"a-b\" image asset name resolves to the symbol \"aB\" which already exists. Try renaming the asset.")

    #warning("The \"a.b\" image asset name resolves to the symbol \"aB\" which already exists. Try renaming the asset.")

    /// The "a10" asset catalog image resource.
    static let a10 = DeveloperToolsSupport.ImageResource(name: "a10", bundle: resourceBundle)

    /// The "a2" asset catalog image resource.
    static let a2 = DeveloperToolsSupport.ImageResource(name: "a2", bundle: resourceBundle)

    #warning("The \"a_b\" image asset name resolves to the symbol \"aB\" which already exists. Try renaming the asset.")

    /// The "e" asset catalog image resource.
    static let e = DeveloperToolsSupport.ImageResource(name: "e", bundle: resourceBundle)

    /// The "f" asset catalog image resource.
    static let f = DeveloperToolsSupport.ImageResource(name: "f", bundle: resourceBundle)

}

