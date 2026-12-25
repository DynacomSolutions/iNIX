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

    /// The "COLOR" asset catalog color resource.
    static let COLOR = DeveloperToolsSupport.ColorResource(name: "COLOR", bundle: resourceBundle)

    /// The "Color Foo" asset catalog color resource.
    static let colorFoo = DeveloperToolsSupport.ColorResource(name: "Color Foo", bundle: resourceBundle)

    #warning("The \"ColorFoo\" color asset name resolves to the symbol \"colorFoo\" which already exists. Try renaming the asset.")

    /// The "Colour" asset catalog color resource.
    static let colour = DeveloperToolsSupport.ColorResource(name: "Colour", bundle: resourceBundle)

    /// The "FOOCOLOR" asset catalog color resource.
    static let FOOCOLOR = DeveloperToolsSupport.ColorResource(name: "FOOCOLOR", bundle: resourceBundle)

    /// The "Foo Color" asset catalog color resource.
    static let foo = DeveloperToolsSupport.ColorResource(name: "Foo Color", bundle: resourceBundle)

    /// The "Foo Colour" asset catalog color resource.
    static let fooColour = DeveloperToolsSupport.ColorResource(name: "Foo Colour", bundle: resourceBundle)

    #warning("The \"FooImage\" color asset name resolves to the symbol \"foo\" which already exists. Try renaming the asset.")

    /// The "HTTPColor" asset catalog color resource.
    static let HTTP = DeveloperToolsSupport.ColorResource(name: "HTTPColor", bundle: resourceBundle)

    /// The "Image" asset catalog color resource.
    static let image = DeveloperToolsSupport.ColorResource(name: "Image", bundle: resourceBundle)

    /// The "Primary Color" asset catalog color resource.
    static let primary = DeveloperToolsSupport.ColorResource(name: "Primary Color", bundle: resourceBundle)

    /// The "Tint Color2" asset catalog color resource.
    static let tintColor2 = DeveloperToolsSupport.ColorResource(name: "Tint Color2", bundle: resourceBundle)

}

// MARK: - Image Symbols -

@available(iOS 17.0, macOS 14.0, tvOS 17.0, watchOS 10.0, *)
extension DeveloperToolsSupport.ImageResource {

}

