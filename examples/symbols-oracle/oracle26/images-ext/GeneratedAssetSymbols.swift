import Foundation
#if canImport(AppKit)
import AppKit
#endif
#if canImport(UIKit)
import UIKit
#endif
#if canImport(SwiftUI)
import SwiftUI
#endif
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

// MARK: - Color Symbol Extensions -

#if canImport(AppKit)
@available(macOS 14.0, *)
@available(macCatalyst, unavailable)
extension AppKit.NSColor {

}
#endif

#if canImport(UIKit)
@available(iOS 17.0, tvOS 17.0, *)
@available(watchOS, unavailable)
extension UIKit.UIColor {

}
#endif

#if canImport(SwiftUI)
@available(iOS 17.0, macOS 14.0, tvOS 17.0, watchOS 10.0, *)
extension SwiftUI.Color {

}

@available(iOS 17.0, macOS 14.0, tvOS 17.0, watchOS 10.0, *)
extension SwiftUI.ShapeStyle where Self == SwiftUI.Color {

}
#endif

// MARK: - Image Symbol Extensions -

#if canImport(AppKit)
@available(macOS 14.0, *)
@available(macCatalyst, unavailable)
extension AppKit.NSImage {

    /// The "1" asset catalog image.
    static var _1: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: ._1)
#else
        .init()
#endif
    }

    /// The "123" asset catalog image.
    static var _123: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: ._123)
#else
        .init()
#endif
    }

    /// The "ABC Image" asset catalog image.
    static var ABC: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .ABC)
#else
        .init()
#endif
    }

    /// The "ABc" asset catalog image.
    static var aBc: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .aBc)
#else
        .init()
#endif
    }

    /// The "Ab Cd" asset catalog image.
    static var abCd: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .abCd)
#else
        .init()
#endif
    }

    /// The "Color" asset catalog image.
    static var color: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .color)
#else
        .init()
#endif
    }

    /// The "Colour" asset catalog image.
    static var colour: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .colour)
#else
        .init()
#endif
    }

    /// The "Foo Image Bar" asset catalog image.
    static var fooImageBar: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .fooImageBar)
#else
        .init()
#endif
    }

    /// The "Foo.Bar.Baz" asset catalog image.
    static var fooBarBaz: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .fooBarBaz)
#else
        .init()
#endif
    }

    /// The "FooColor" asset catalog image.
    static var foo: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .foo)
#else
        .init()
#endif
    }

    /// The "HTTPServer" asset catalog image.
    static var httpServer: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .httpServer)
#else
        .init()
#endif
    }

    /// The "I" asset catalog image.
    static var I: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .I)
#else
        .init()
#endif
    }

    /// The "IMAGE" asset catalog image.
    static var IMAGE: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .IMAGE)
#else
        .init()
#endif
    }

    /// The "Image2" asset catalog image.
    static var image2: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .image2)
#else
        .init()
#endif
    }

    /// The "ImageFoo" asset catalog image.
    static var imageFoo: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .imageFoo)
#else
        .init()
#endif
    }

    /// The "ImageImage" asset catalog image.
    static var image: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .image)
#else
        .init()
#endif
    }

    /// The "Img3" asset catalog image.
    static var img3: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .img3)
#else
        .init()
#endif
    }

    /// The "Mixed_UP_case" asset catalog image.
    static var mixedUPCase: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .mixedUPCase)
#else
        .init()
#endif
    }

    /// The "My Photo Image" asset catalog image.
    static var myPhoto: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .myPhoto)
#else
        .init()
#endif
    }

    /// The "MyURLLogo" asset catalog image.
    static var myURLLogo: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .myURLLogo)
#else
        .init()
#endif
    }

    /// The "Photo Images" asset catalog image.
    static var photoImages: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .photoImages)
#else
        .init()
#endif
    }

    /// The "Photo_Image" asset catalog image.
    static var photo: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .photo)
#else
        .init()
#endif
    }

    /// The "TITLE CASE" asset catalog image.
    static var TITLE_CASE: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .TITLE_CASE)
#else
        .init()
#endif
    }

    /// The "TitleCase" asset catalog image.
    static var titleCase: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .titleCase)
#else
        .init()
#endif
    }

    /// The "XMLHttp" asset catalog image.
    static var xmlHttp: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .xmlHttp)
#else
        .init()
#endif
    }

    /// The "__x" asset catalog image.
    static var x: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .x)
#else
        .init()
#endif
    }

    /// The "_under" asset catalog image.
    static var under: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .under)
#else
        .init()
#endif
    }

    /// The "a b c" asset catalog image.
    static var aBC: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .aBC)
#else
        .init()
#endif
    }

    /// The "a1B2" asset catalog image.
    static var a1B2: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .a1B2)
#else
        .init()
#endif
    }

    /// The "foo-2bar" asset catalog image.
    static var foo2Bar: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .foo2Bar)
#else
        .init()
#endif
    }

    /// The "iOSLogo" asset catalog image.
    static var iOSLogo: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .iOSLogo)
#else
        .init()
#endif
    }

    /// The "iPhone" asset catalog image.
    static var iPhone: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .iPhone)
#else
        .init()
#endif
    }

    /// The "x y" asset catalog image.
    static var xY: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .xY)
#else
        .init()
#endif
    }

}
#endif

#if canImport(UIKit)
@available(iOS 17.0, tvOS 17.0, *)
@available(watchOS, unavailable)
extension UIKit.UIImage {

    /// The "1" asset catalog image.
    static var _1: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: ._1)
#else
        .init()
#endif
    }

    /// The "123" asset catalog image.
    static var _123: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: ._123)
#else
        .init()
#endif
    }

    /// The "ABC Image" asset catalog image.
    static var ABC: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .ABC)
#else
        .init()
#endif
    }

    /// The "ABc" asset catalog image.
    static var aBc: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .aBc)
#else
        .init()
#endif
    }

    /// The "Ab Cd" asset catalog image.
    static var abCd: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .abCd)
#else
        .init()
#endif
    }

    /// The "Color" asset catalog image.
    static var color: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .color)
#else
        .init()
#endif
    }

    /// The "Colour" asset catalog image.
    static var colour: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .colour)
#else
        .init()
#endif
    }

    /// The "Foo Image Bar" asset catalog image.
    static var fooImageBar: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .fooImageBar)
#else
        .init()
#endif
    }

    /// The "Foo.Bar.Baz" asset catalog image.
    static var fooBarBaz: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .fooBarBaz)
#else
        .init()
#endif
    }

    /// The "FooColor" asset catalog image.
    static var foo: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .foo)
#else
        .init()
#endif
    }

    /// The "HTTPServer" asset catalog image.
    static var httpServer: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .httpServer)
#else
        .init()
#endif
    }

    /// The "I" asset catalog image.
    static var I: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .I)
#else
        .init()
#endif
    }

    /// The "IMAGE" asset catalog image.
    static var IMAGE: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .IMAGE)
#else
        .init()
#endif
    }

    /// The "Image2" asset catalog image.
    static var image2: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .image2)
#else
        .init()
#endif
    }

    /// The "ImageFoo" asset catalog image.
    static var imageFoo: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .imageFoo)
#else
        .init()
#endif
    }

    /// The "ImageImage" asset catalog image.
    static var image: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .image)
#else
        .init()
#endif
    }

    /// The "Img3" asset catalog image.
    static var img3: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .img3)
#else
        .init()
#endif
    }

    /// The "Mixed_UP_case" asset catalog image.
    static var mixedUPCase: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .mixedUPCase)
#else
        .init()
#endif
    }

    /// The "My Photo Image" asset catalog image.
    static var myPhoto: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .myPhoto)
#else
        .init()
#endif
    }

    /// The "MyURLLogo" asset catalog image.
    static var myURLLogo: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .myURLLogo)
#else
        .init()
#endif
    }

    /// The "Photo Images" asset catalog image.
    static var photoImages: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .photoImages)
#else
        .init()
#endif
    }

    /// The "Photo_Image" asset catalog image.
    static var photo: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .photo)
#else
        .init()
#endif
    }

    /// The "TITLE CASE" asset catalog image.
    static var TITLE_CASE: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .TITLE_CASE)
#else
        .init()
#endif
    }

    /// The "TitleCase" asset catalog image.
    static var titleCase: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .titleCase)
#else
        .init()
#endif
    }

    /// The "XMLHttp" asset catalog image.
    static var xmlHttp: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .xmlHttp)
#else
        .init()
#endif
    }

    /// The "__x" asset catalog image.
    static var x: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .x)
#else
        .init()
#endif
    }

    /// The "_under" asset catalog image.
    static var under: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .under)
#else
        .init()
#endif
    }

    /// The "a b c" asset catalog image.
    static var aBC: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .aBC)
#else
        .init()
#endif
    }

    /// The "a1B2" asset catalog image.
    static var a1B2: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .a1B2)
#else
        .init()
#endif
    }

    /// The "foo-2bar" asset catalog image.
    static var foo2Bar: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .foo2Bar)
#else
        .init()
#endif
    }

    /// The "iOSLogo" asset catalog image.
    static var iOSLogo: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .iOSLogo)
#else
        .init()
#endif
    }

    /// The "iPhone" asset catalog image.
    static var iPhone: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .iPhone)
#else
        .init()
#endif
    }

    /// The "x y" asset catalog image.
    static var xY: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .xY)
#else
        .init()
#endif
    }

}
#endif

// MARK: - Thinnable Asset Support -

@available(iOS 17.0, macOS 14.0, tvOS 17.0, watchOS 10.0, *)
@available(watchOS, unavailable)
extension DeveloperToolsSupport.ColorResource {

    private init?(thinnableName: Swift.String, bundle: Foundation.Bundle) {
#if canImport(AppKit) && os(macOS)
        if AppKit.NSColor(named: NSColor.Name(thinnableName), bundle: bundle) != nil {
            self.init(name: thinnableName, bundle: bundle)
        } else {
            return nil
        }
#elseif canImport(UIKit) && !os(watchOS)
        if UIKit.UIColor(named: thinnableName, in: bundle, compatibleWith: nil) != nil {
            self.init(name: thinnableName, bundle: bundle)
        } else {
            return nil
        }
#else
        return nil
#endif
    }

}

#if canImport(UIKit)
@available(iOS 17.0, tvOS 17.0, *)
@available(watchOS, unavailable)
extension UIKit.UIColor {

    private convenience init?(thinnableResource: DeveloperToolsSupport.ColorResource?) {
#if !os(watchOS)
        if let resource = thinnableResource {
            self.init(resource: resource)
        } else {
            return nil
        }
#else
        return nil
#endif
    }

}
#endif

#if canImport(SwiftUI)
@available(iOS 17.0, macOS 14.0, tvOS 17.0, watchOS 10.0, *)
extension SwiftUI.Color {

    private init?(thinnableResource: DeveloperToolsSupport.ColorResource?) {
        if let resource = thinnableResource {
            self.init(resource)
        } else {
            return nil
        }
    }

}

@available(iOS 17.0, macOS 14.0, tvOS 17.0, watchOS 10.0, *)
extension SwiftUI.ShapeStyle where Self == SwiftUI.Color {

    private init?(thinnableResource: DeveloperToolsSupport.ColorResource?) {
        if let resource = thinnableResource {
            self.init(resource)
        } else {
            return nil
        }
    }

}
#endif

@available(iOS 17.0, macOS 14.0, tvOS 17.0, watchOS 10.0, *)
@available(watchOS, unavailable)
extension DeveloperToolsSupport.ImageResource {

    private init?(thinnableName: Swift.String, bundle: Foundation.Bundle) {
#if canImport(AppKit) && os(macOS)
        if bundle.image(forResource: NSImage.Name(thinnableName)) != nil {
            self.init(name: thinnableName, bundle: bundle)
        } else {
            return nil
        }
#elseif canImport(UIKit) && !os(watchOS)
        if UIKit.UIImage(named: thinnableName, in: bundle, compatibleWith: nil) != nil {
            self.init(name: thinnableName, bundle: bundle)
        } else {
            return nil
        }
#else
        return nil
#endif
    }

}

#if canImport(AppKit)
@available(macOS 14.0, *)
@available(macCatalyst, unavailable)
extension AppKit.NSImage {

    private convenience init?(thinnableResource: DeveloperToolsSupport.ImageResource?) {
#if !targetEnvironment(macCatalyst)
        if let resource = thinnableResource {
            self.init(resource: resource)
        } else {
            return nil
        }
#else
        return nil
#endif
    }

}
#endif

#if canImport(UIKit)
@available(iOS 17.0, tvOS 17.0, *)
@available(watchOS, unavailable)
extension UIKit.UIImage {

    private convenience init?(thinnableResource: DeveloperToolsSupport.ImageResource?) {
#if !os(watchOS)
        if let resource = thinnableResource {
            self.init(resource: resource)
        } else {
            return nil
        }
#else
        return nil
#endif
    }

}
#endif

