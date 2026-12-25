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

// MARK: - Color Symbol Extensions -

#if canImport(AppKit)
@available(macOS 14.0, *)
@available(macCatalyst, unavailable)
extension AppKit.NSColor {

    /// The "COLOR" asset catalog color.
    static var COLOR: AppKit.NSColor {
#if !targetEnvironment(macCatalyst)
        .init(resource: .COLOR)
#else
        .init()
#endif
    }

    /// The "Color Foo" asset catalog color.
    static var colorFoo: AppKit.NSColor {
#if !targetEnvironment(macCatalyst)
        .init(resource: .colorFoo)
#else
        .init()
#endif
    }

    /// The "Colour" asset catalog color.
    static var colour: AppKit.NSColor {
#if !targetEnvironment(macCatalyst)
        .init(resource: .colour)
#else
        .init()
#endif
    }

    /// The "FOOCOLOR" asset catalog color.
    static var FOOCOLOR: AppKit.NSColor {
#if !targetEnvironment(macCatalyst)
        .init(resource: .FOOCOLOR)
#else
        .init()
#endif
    }

    /// The "Foo Color" asset catalog color.
    static var foo: AppKit.NSColor {
#if !targetEnvironment(macCatalyst)
        .init(resource: .foo)
#else
        .init()
#endif
    }

    /// The "Foo Colour" asset catalog color.
    static var fooColour: AppKit.NSColor {
#if !targetEnvironment(macCatalyst)
        .init(resource: .fooColour)
#else
        .init()
#endif
    }

    /// The "HTTPColor" asset catalog color.
    static var HTTP: AppKit.NSColor {
#if !targetEnvironment(macCatalyst)
        .init(resource: .HTTP)
#else
        .init()
#endif
    }

    /// The "Image" asset catalog color.
    static var image: AppKit.NSColor {
#if !targetEnvironment(macCatalyst)
        .init(resource: .image)
#else
        .init()
#endif
    }

    /// The "Primary Color" asset catalog color.
    static var primary: AppKit.NSColor {
#if !targetEnvironment(macCatalyst)
        .init(resource: .primary)
#else
        .init()
#endif
    }

    /// The "Tint Color2" asset catalog color.
    static var tintColor2: AppKit.NSColor {
#if !targetEnvironment(macCatalyst)
        .init(resource: .tintColor2)
#else
        .init()
#endif
    }

}
#endif

#if canImport(UIKit)
@available(iOS 17.0, tvOS 17.0, *)
@available(watchOS, unavailable)
extension UIKit.UIColor {

    /// The "COLOR" asset catalog color.
    static var COLOR: UIKit.UIColor {
#if !os(watchOS)
        .init(resource: .COLOR)
#else
        .init()
#endif
    }

    /// The "Color Foo" asset catalog color.
    static var colorFoo: UIKit.UIColor {
#if !os(watchOS)
        .init(resource: .colorFoo)
#else
        .init()
#endif
    }

    /// The "Colour" asset catalog color.
    static var colour: UIKit.UIColor {
#if !os(watchOS)
        .init(resource: .colour)
#else
        .init()
#endif
    }

    /// The "FOOCOLOR" asset catalog color.
    static var FOOCOLOR: UIKit.UIColor {
#if !os(watchOS)
        .init(resource: .FOOCOLOR)
#else
        .init()
#endif
    }

    /// The "Foo Color" asset catalog color.
    static var foo: UIKit.UIColor {
#if !os(watchOS)
        .init(resource: .foo)
#else
        .init()
#endif
    }

    /// The "Foo Colour" asset catalog color.
    static var fooColour: UIKit.UIColor {
#if !os(watchOS)
        .init(resource: .fooColour)
#else
        .init()
#endif
    }

    /// The "HTTPColor" asset catalog color.
    static var HTTP: UIKit.UIColor {
#if !os(watchOS)
        .init(resource: .HTTP)
#else
        .init()
#endif
    }

    /// The "Image" asset catalog color.
    static var image: UIKit.UIColor {
#if !os(watchOS)
        .init(resource: .image)
#else
        .init()
#endif
    }

    /// The "Primary Color" asset catalog color.
    static var primary: UIKit.UIColor {
#if !os(watchOS)
        .init(resource: .primary)
#else
        .init()
#endif
    }

    /// The "Tint Color2" asset catalog color.
    static var tintColor2: UIKit.UIColor {
#if !os(watchOS)
        .init(resource: .tintColor2)
#else
        .init()
#endif
    }

}
#endif

#if canImport(SwiftUI)
@available(iOS 17.0, macOS 14.0, tvOS 17.0, watchOS 10.0, *)
extension SwiftUI.Color {

    /// The "COLOR" asset catalog color.
    static var COLOR: SwiftUI.Color { .init(.COLOR) }

    /// The "Color Foo" asset catalog color.
    static var colorFoo: SwiftUI.Color { .init(.colorFoo) }

    /// The "Colour" asset catalog color.
    static var colour: SwiftUI.Color { .init(.colour) }

    /// The "FOOCOLOR" asset catalog color.
    static var FOOCOLOR: SwiftUI.Color { .init(.FOOCOLOR) }

    /// The "Foo Color" asset catalog color.
    static var foo: SwiftUI.Color { .init(.foo) }

    /// The "Foo Colour" asset catalog color.
    static var fooColour: SwiftUI.Color { .init(.fooColour) }

    /// The "HTTPColor" asset catalog color.
    static var HTTP: SwiftUI.Color { .init(.HTTP) }

    /// The "Image" asset catalog color.
    static var image: SwiftUI.Color { .init(.image) }

    #warning("The \"Primary Color\" color asset name resolves to a conflicting Color symbol \"primary\". Try renaming the asset.")

    /// The "Tint Color2" asset catalog color.
    static var tintColor2: SwiftUI.Color { .init(.tintColor2) }

}

@available(iOS 17.0, macOS 14.0, tvOS 17.0, watchOS 10.0, *)
extension SwiftUI.ShapeStyle where Self == SwiftUI.Color {

    /// The "COLOR" asset catalog color.
    static var COLOR: SwiftUI.Color { .init(.COLOR) }

    /// The "Color Foo" asset catalog color.
    static var colorFoo: SwiftUI.Color { .init(.colorFoo) }

    /// The "Colour" asset catalog color.
    static var colour: SwiftUI.Color { .init(.colour) }

    /// The "FOOCOLOR" asset catalog color.
    static var FOOCOLOR: SwiftUI.Color { .init(.FOOCOLOR) }

    /// The "Foo Color" asset catalog color.
    static var foo: SwiftUI.Color { .init(.foo) }

    /// The "Foo Colour" asset catalog color.
    static var fooColour: SwiftUI.Color { .init(.fooColour) }

    /// The "HTTPColor" asset catalog color.
    static var HTTP: SwiftUI.Color { .init(.HTTP) }

    /// The "Image" asset catalog color.
    static var image: SwiftUI.Color { .init(.image) }

    /// The "Tint Color2" asset catalog color.
    static var tintColor2: SwiftUI.Color { .init(.tintColor2) }

}
#endif

// MARK: - Image Symbol Extensions -

#if canImport(AppKit)
@available(macOS 14.0, *)
@available(macCatalyst, unavailable)
extension AppKit.NSImage {

}
#endif

#if canImport(UIKit)
@available(iOS 17.0, tvOS 17.0, *)
@available(watchOS, unavailable)
extension UIKit.UIImage {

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

#if canImport(AppKit)
@available(macOS 14.0, *)
@available(macCatalyst, unavailable)
extension AppKit.NSColor {

    private convenience init?(thinnableResource: DeveloperToolsSupport.ColorResource?) {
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

