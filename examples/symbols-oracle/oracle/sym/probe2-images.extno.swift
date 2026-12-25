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

    /// The "1" asset catalog image resource.
    static let _1 = DeveloperToolsSupport.ImageResource(name: "1", bundle: resourceBundle)

    /// The "123" asset catalog image resource.
    static let _123 = DeveloperToolsSupport.ImageResource(name: "123", bundle: resourceBundle)

    /// The "ABC Image" asset catalog image resource.
    static let ABC = DeveloperToolsSupport.ImageResource(name: "ABC Image", bundle: resourceBundle)

    /// The "ABc" asset catalog image resource.
    static let aBc = DeveloperToolsSupport.ImageResource(name: "ABc", bundle: resourceBundle)

    /// The "Ab Cd" asset catalog image resource.
    static let abCd = DeveloperToolsSupport.ImageResource(name: "Ab Cd", bundle: resourceBundle)

    /// The "Color" asset catalog image resource.
    static let color = DeveloperToolsSupport.ImageResource(name: "Color", bundle: resourceBundle)

    /// The "Colour" asset catalog image resource.
    static let colour = DeveloperToolsSupport.ImageResource(name: "Colour", bundle: resourceBundle)

    /// The "Foo Image Bar" asset catalog image resource.
    static let fooImageBar = DeveloperToolsSupport.ImageResource(name: "Foo Image Bar", bundle: resourceBundle)

    /// The "Foo.Bar.Baz" asset catalog image resource.
    static let fooBarBaz = DeveloperToolsSupport.ImageResource(name: "Foo.Bar.Baz", bundle: resourceBundle)

    /// The "FooColor" asset catalog image resource.
    static let foo = DeveloperToolsSupport.ImageResource(name: "FooColor", bundle: resourceBundle)

    #warning("The \"FooIMAGE\" image asset name resolves to the symbol \"foo\" which already exists. Try renaming the asset.")

    /// The "HTTPServer" asset catalog image resource.
    static let httpServer = DeveloperToolsSupport.ImageResource(name: "HTTPServer", bundle: resourceBundle)

    /// The "I" asset catalog image resource.
    static let I = DeveloperToolsSupport.ImageResource(name: "I", bundle: resourceBundle)

    /// The "IMAGE" asset catalog image resource.
    static let IMAGE = DeveloperToolsSupport.ImageResource(name: "IMAGE", bundle: resourceBundle)

    /// The "Image2" asset catalog image resource.
    static let image2 = DeveloperToolsSupport.ImageResource(name: "Image2", bundle: resourceBundle)

    /// The "ImageFoo" asset catalog image resource.
    static let imageFoo = DeveloperToolsSupport.ImageResource(name: "ImageFoo", bundle: resourceBundle)

    /// The "ImageImage" asset catalog image resource.
    static let image = DeveloperToolsSupport.ImageResource(name: "ImageImage", bundle: resourceBundle)

    /// The "Img3" asset catalog image resource.
    static let img3 = DeveloperToolsSupport.ImageResource(name: "Img3", bundle: resourceBundle)

    /// The "Mixed_UP_case" asset catalog image resource.
    static let mixedUPCase = DeveloperToolsSupport.ImageResource(name: "Mixed_UP_case", bundle: resourceBundle)

    /// The "My Photo Image" asset catalog image resource.
    static let myPhoto = DeveloperToolsSupport.ImageResource(name: "My Photo Image", bundle: resourceBundle)

    /// The "MyURLLogo" asset catalog image resource.
    static let myURLLogo = DeveloperToolsSupport.ImageResource(name: "MyURLLogo", bundle: resourceBundle)

    /// The "Photo Images" asset catalog image resource.
    static let photoImages = DeveloperToolsSupport.ImageResource(name: "Photo Images", bundle: resourceBundle)

    /// The "Photo_Image" asset catalog image resource.
    static let photo = DeveloperToolsSupport.ImageResource(name: "Photo_Image", bundle: resourceBundle)

    /// The "TITLE CASE" asset catalog image resource.
    static let TITLE_CASE = DeveloperToolsSupport.ImageResource(name: "TITLE CASE", bundle: resourceBundle)

    /// The "TitleCase" asset catalog image resource.
    static let titleCase = DeveloperToolsSupport.ImageResource(name: "TitleCase", bundle: resourceBundle)

    /// The "XMLHttp" asset catalog image resource.
    static let xmlHttp = DeveloperToolsSupport.ImageResource(name: "XMLHttp", bundle: resourceBundle)

    /// The "__x" asset catalog image resource.
    static let x = DeveloperToolsSupport.ImageResource(name: "__x", bundle: resourceBundle)

    /// The "_under" asset catalog image resource.
    static let under = DeveloperToolsSupport.ImageResource(name: "_under", bundle: resourceBundle)

    /// The "a b c" asset catalog image resource.
    static let aBC = DeveloperToolsSupport.ImageResource(name: "a b c", bundle: resourceBundle)

    /// The "a1B2" asset catalog image resource.
    static let a1B2 = DeveloperToolsSupport.ImageResource(name: "a1B2", bundle: resourceBundle)

    #warning("The \"foo image\" image asset name resolves to the symbol \"foo\" which already exists. Try renaming the asset.")

    /// The "foo-2bar" asset catalog image resource.
    static let foo2Bar = DeveloperToolsSupport.ImageResource(name: "foo-2bar", bundle: resourceBundle)

    #warning("The \"foo-Image\" image asset name resolves to the symbol \"foo\" which already exists. Try renaming the asset.")

    #warning("The \"foo2bar\" image asset name resolves to the symbol \"foo2Bar\" which already exists. Try renaming the asset.")

    /// The "iOSLogo" asset catalog image resource.
    static let iOSLogo = DeveloperToolsSupport.ImageResource(name: "iOSLogo", bundle: resourceBundle)

    /// The "iPhone" asset catalog image resource.
    static let iPhone = DeveloperToolsSupport.ImageResource(name: "iPhone", bundle: resourceBundle)

    #warning("The \"photoIMAGE\" image asset name resolves to the symbol \"photo\" which already exists. Try renaming the asset.")

    /// The "x y" asset catalog image resource.
    static let xY = DeveloperToolsSupport.ImageResource(name: "x y", bundle: resourceBundle)

    #warning("The \"x_\" image asset name resolves to the symbol \"x\" which already exists. Try renaming the asset.")

}

