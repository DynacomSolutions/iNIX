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

@available(iOS 11.0, macOS 10.13, tvOS 11.0, *)
extension ColorResource {

    /// The "1st colour" asset catalog color resource.
    static let _1StColour = ColorResource(name: "1st colour", bundle: resourceBundle)

    /// The "AccentColor" asset catalog color resource.
    static let accent = ColorResource(name: "AccentColor", bundle: resourceBundle)

    /// The "Brand" asset catalog color resource.
    static let brand = ColorResource(name: "Brand", bundle: resourceBundle)

    /// The "Label Color" asset catalog color resource.
    static let label = ColorResource(name: "Label Color", bundle: resourceBundle)

    /// The "accent-teal" asset catalog color resource.
    static let accentTeal = ColorResource(name: "accent-teal", bundle: resourceBundle)

    /// The "groupedColour" asset catalog color resource.
    static let groupedColour = ColorResource(name: "groupedColour", bundle: resourceBundle)

    /// The "lower" asset catalog color resource.
    static let lower = ColorResource(name: "lower", bundle: resourceBundle)

    /// The "Icons" asset catalog resource namespace.
    enum Icons {

        /// The "Icons/tint" asset catalog color resource.
        static let tint = ColorResource(name: "Icons/tint", bundle: resourceBundle)

    }

}

// MARK: - Image Symbols -

@available(iOS 11.0, macOS 10.7, tvOS 11.0, *)
extension ImageResource {

    /// The "-lead" asset catalog image resource.
    static let lead = ImageResource(name: "-lead", bundle: resourceBundle)

    /// The "2fast" asset catalog image resource.
    static let _2Fast = ImageResource(name: "2fast", bundle: resourceBundle)

    /// The "Dot.Name" asset catalog image resource.
    static let dotName = ImageResource(name: "Dot.Name", bundle: resourceBundle)

    /// The "Plain" asset catalog image resource.
    static let plain = ImageResource(name: "Plain", bundle: resourceBundle)

    /// The "UPPER" asset catalog image resource.
    static let UPPER = ImageResource(name: "UPPER", bundle: resourceBundle)

    /// The "URLImage" asset catalog image resource.
    static let URL = ImageResource(name: "URLImage", bundle: resourceBundle)

    /// The "Ünder" asset catalog image resource.
    static let ünder = ImageResource(name: "Ünder", bundle: resourceBundle)

    /// The "a--b" asset catalog image resource.
    static let aB = ImageResource(name: "a--b", bundle: resourceBundle)

    /// The "café" asset catalog image resource.
    static let café = ImageResource(name: "café", bundle: resourceBundle)

    /// The "class" asset catalog image resource.
    static let `class` = ImageResource(name: "class", bundle: resourceBundle)

    /// The "default" asset catalog image resource.
    static let `default` = ImageResource(name: "default", bundle: resourceBundle)

    /// The "grouped" asset catalog image resource.
    static let grouped = ImageResource(name: "grouped", bundle: resourceBundle)

    /// The "Mixed" asset catalog resource namespace.
    enum Mixed {

        /// The "Mixed/inner" asset catalog image resource.
        static let inner = ImageResource(name: "Mixed/inner", bundle: resourceBundle)

    }

    /// The "Icons" asset catalog resource namespace.
    enum Icons {

        /// The "Icons/Deep" asset catalog resource namespace.
        enum Deep {

            /// The "Icons/Deep/leaf" asset catalog image resource.
            static let leaf = ImageResource(name: "Icons/Deep/leaf", bundle: resourceBundle)

        }

        /// The "Icons/my-star" asset catalog image resource.
        static let myStar = ImageResource(name: "Icons/my-star", bundle: resourceBundle)

        /// The "Icons/star" asset catalog image resource.
        static let star = ImageResource(name: "Icons/star", bundle: resourceBundle)

    }

    /// The "my image" asset catalog image resource.
    static let my = ImageResource(name: "my image", bundle: resourceBundle)

    #warning("The \"my-image\" image asset name resolves to the symbol \"my\" which already exists. Try renaming the asset.")

    #warning("The \"my_image\" image asset name resolves to the symbol \"my\" which already exists. Try renaming the asset.")

    /// The "trail-" asset catalog image resource.
    static let trail = ImageResource(name: "trail-", bundle: resourceBundle)

    /// The "x" asset catalog image resource.
    static let x = ImageResource(name: "x", bundle: resourceBundle)

}

// MARK: - Color Symbol Extensions -

#if canImport(AppKit)
@available(macOS 10.13, *)
@available(macCatalyst, unavailable)
extension AppKit.NSColor {

    /// The "1st colour" asset catalog color.
    static var _1StColour: AppKit.NSColor {
#if !targetEnvironment(macCatalyst)
        .init(resource: ._1StColour)
#else
        .init()
#endif
    }

    /// The "AccentColor" asset catalog color.
    static var accent: AppKit.NSColor {
#if !targetEnvironment(macCatalyst)
        .init(resource: .accent)
#else
        .init()
#endif
    }

    /// The "Brand" asset catalog color.
    static var brand: AppKit.NSColor {
#if !targetEnvironment(macCatalyst)
        .init(resource: .brand)
#else
        .init()
#endif
    }

    /// The "Label Color" asset catalog color.
    static var label: AppKit.NSColor {
#if !targetEnvironment(macCatalyst)
        .init(resource: .label)
#else
        .init()
#endif
    }

    /// The "accent-teal" asset catalog color.
    static var accentTeal: AppKit.NSColor {
#if !targetEnvironment(macCatalyst)
        .init(resource: .accentTeal)
#else
        .init()
#endif
    }

    /// The "groupedColour" asset catalog color.
    static var groupedColour: AppKit.NSColor {
#if !targetEnvironment(macCatalyst)
        .init(resource: .groupedColour)
#else
        .init()
#endif
    }

    /// The "lower" asset catalog color.
    static var lower: AppKit.NSColor {
#if !targetEnvironment(macCatalyst)
        .init(resource: .lower)
#else
        .init()
#endif
    }

    /// The "Icons" asset catalog resource namespace.
    enum Icons {

        /// The "Icons/tint" asset catalog color.
        static var tint: AppKit.NSColor {
#if !targetEnvironment(macCatalyst)
            .init(resource: .Icons.tint)
#else
            .init()
#endif
        }

    }

}
#endif

#if canImport(UIKit)
@available(iOS 11.0, tvOS 11.0, *)
@available(watchOS, unavailable)
extension UIKit.UIColor {

    /// The "1st colour" asset catalog color.
    static var _1StColour: UIKit.UIColor {
#if !os(watchOS)
        .init(resource: ._1StColour)
#else
        .init()
#endif
    }

    /// The "AccentColor" asset catalog color.
    static var accent: UIKit.UIColor {
#if !os(watchOS)
        .init(resource: .accent)
#else
        .init()
#endif
    }

    /// The "Brand" asset catalog color.
    static var brand: UIKit.UIColor {
#if !os(watchOS)
        .init(resource: .brand)
#else
        .init()
#endif
    }

    #warning("The \"Label Color\" color asset name resolves to a conflicting UIColor symbol \"label\". Try renaming the asset.")

    /// The "accent-teal" asset catalog color.
    static var accentTeal: UIKit.UIColor {
#if !os(watchOS)
        .init(resource: .accentTeal)
#else
        .init()
#endif
    }

    /// The "groupedColour" asset catalog color.
    static var groupedColour: UIKit.UIColor {
#if !os(watchOS)
        .init(resource: .groupedColour)
#else
        .init()
#endif
    }

    /// The "lower" asset catalog color.
    static var lower: UIKit.UIColor {
#if !os(watchOS)
        .init(resource: .lower)
#else
        .init()
#endif
    }

    /// The "Icons" asset catalog resource namespace.
    enum Icons {

        /// The "Icons/tint" asset catalog color.
        static var tint: UIKit.UIColor {
#if !os(watchOS)
            .init(resource: .Icons.tint)
#else
            .init()
#endif
        }

    }

}
#endif

#if canImport(SwiftUI)
@available(iOS 13.0, macOS 10.15, tvOS 13.0, watchOS 6.0, *)
extension SwiftUI.Color {

    /// The "1st colour" asset catalog color.
    static var _1StColour: SwiftUI.Color { .init(._1StColour) }

    /// The "AccentColor" asset catalog color.
    static var accent: SwiftUI.Color { .init(.accent) }

    /// The "Brand" asset catalog color.
    static var brand: SwiftUI.Color { .init(.brand) }

    /// The "Label Color" asset catalog color.
    static var label: SwiftUI.Color { .init(.label) }

    /// The "accent-teal" asset catalog color.
    static var accentTeal: SwiftUI.Color { .init(.accentTeal) }

    /// The "groupedColour" asset catalog color.
    static var groupedColour: SwiftUI.Color { .init(.groupedColour) }

    /// The "lower" asset catalog color.
    static var lower: SwiftUI.Color { .init(.lower) }

    /// The "Icons" asset catalog resource namespace.
    enum Icons {

        /// The "Icons/tint" asset catalog color.
        static var tint: SwiftUI.Color { .init(.Icons.tint) }

    }

}

@available(iOS 13.0, macOS 10.15, tvOS 13.0, watchOS 6.0, *)
extension SwiftUI.ShapeStyle where Self == SwiftUI.Color {

    /// The "1st colour" asset catalog color.
    static var _1StColour: SwiftUI.Color { .init(._1StColour) }

    /// The "AccentColor" asset catalog color.
    static var accent: SwiftUI.Color { .init(.accent) }

    /// The "Brand" asset catalog color.
    static var brand: SwiftUI.Color { .init(.brand) }

    /// The "Label Color" asset catalog color.
    static var label: SwiftUI.Color { .init(.label) }

    /// The "accent-teal" asset catalog color.
    static var accentTeal: SwiftUI.Color { .init(.accentTeal) }

    /// The "groupedColour" asset catalog color.
    static var groupedColour: SwiftUI.Color { .init(.groupedColour) }

    /// The "lower" asset catalog color.
    static var lower: SwiftUI.Color { .init(.lower) }

}
#endif

// MARK: - Image Symbol Extensions -

#if canImport(AppKit)
@available(macOS 10.7, *)
@available(macCatalyst, unavailable)
extension AppKit.NSImage {

    /// The "-lead" asset catalog image.
    static var lead: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .lead)
#else
        .init()
#endif
    }

    /// The "2fast" asset catalog image.
    static var _2Fast: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: ._2Fast)
#else
        .init()
#endif
    }

    /// The "Dot.Name" asset catalog image.
    static var dotName: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .dotName)
#else
        .init()
#endif
    }

    /// The "Plain" asset catalog image.
    static var plain: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .plain)
#else
        .init()
#endif
    }

    /// The "UPPER" asset catalog image.
    static var UPPER: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .UPPER)
#else
        .init()
#endif
    }

    /// The "URLImage" asset catalog image.
    static var URL: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .URL)
#else
        .init()
#endif
    }

    /// The "Ünder" asset catalog image.
    static var ünder: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .ünder)
#else
        .init()
#endif
    }

    /// The "a--b" asset catalog image.
    static var aB: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .aB)
#else
        .init()
#endif
    }

    /// The "café" asset catalog image.
    static var café: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .café)
#else
        .init()
#endif
    }

    /// The "class" asset catalog image.
    static var `class`: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .`class`)
#else
        .init()
#endif
    }

    /// The "default" asset catalog image.
    static var `default`: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .`default`)
#else
        .init()
#endif
    }

    /// The "grouped" asset catalog image.
    static var grouped: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .grouped)
#else
        .init()
#endif
    }

    /// The "Mixed" asset catalog resource namespace.
    enum Mixed {

        /// The "Mixed/inner" asset catalog image.
        static var inner: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
            .init(resource: .Mixed.inner)
#else
            .init()
#endif
        }

    }

    /// The "Icons" asset catalog resource namespace.
    enum Icons {

        /// The "Icons/Deep" asset catalog resource namespace.
        enum Deep {

            /// The "Icons/Deep/leaf" asset catalog image.
            static var leaf: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
                .init(resource: .Icons.Deep.leaf)
#else
                .init()
#endif
            }

        }

        /// The "Icons/my-star" asset catalog image.
        static var myStar: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
            .init(resource: .Icons.myStar)
#else
            .init()
#endif
        }

        /// The "Icons/star" asset catalog image.
        static var star: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
            .init(resource: .Icons.star)
#else
            .init()
#endif
        }

    }

    /// The "my image" asset catalog image.
    static var my: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .my)
#else
        .init()
#endif
    }

    /// The "trail-" asset catalog image.
    static var trail: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .trail)
#else
        .init()
#endif
    }

    /// The "x" asset catalog image.
    static var x: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .x)
#else
        .init()
#endif
    }

}
#endif

#if canImport(UIKit)
@available(iOS 11.0, tvOS 11.0, *)
@available(watchOS, unavailable)
extension UIKit.UIImage {

    /// The "-lead" asset catalog image.
    static var lead: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .lead)
#else
        .init()
#endif
    }

    /// The "2fast" asset catalog image.
    static var _2Fast: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: ._2Fast)
#else
        .init()
#endif
    }

    /// The "Dot.Name" asset catalog image.
    static var dotName: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .dotName)
#else
        .init()
#endif
    }

    /// The "Plain" asset catalog image.
    static var plain: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .plain)
#else
        .init()
#endif
    }

    /// The "UPPER" asset catalog image.
    static var UPPER: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .UPPER)
#else
        .init()
#endif
    }

    /// The "URLImage" asset catalog image.
    static var URL: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .URL)
#else
        .init()
#endif
    }

    /// The "Ünder" asset catalog image.
    static var ünder: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .ünder)
#else
        .init()
#endif
    }

    /// The "a--b" asset catalog image.
    static var aB: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .aB)
#else
        .init()
#endif
    }

    /// The "café" asset catalog image.
    static var café: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .café)
#else
        .init()
#endif
    }

    /// The "class" asset catalog image.
    static var `class`: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .`class`)
#else
        .init()
#endif
    }

    /// The "default" asset catalog image.
    static var `default`: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .`default`)
#else
        .init()
#endif
    }

    /// The "grouped" asset catalog image.
    static var grouped: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .grouped)
#else
        .init()
#endif
    }

    /// The "Mixed" asset catalog resource namespace.
    enum Mixed {

        /// The "Mixed/inner" asset catalog image.
        static var inner: UIKit.UIImage {
#if !os(watchOS)
            .init(resource: .Mixed.inner)
#else
            .init()
#endif
        }

    }

    /// The "Icons" asset catalog resource namespace.
    enum Icons {

        /// The "Icons/Deep" asset catalog resource namespace.
        enum Deep {

            /// The "Icons/Deep/leaf" asset catalog image.
            static var leaf: UIKit.UIImage {
#if !os(watchOS)
                .init(resource: .Icons.Deep.leaf)
#else
                .init()
#endif
            }

        }

        /// The "Icons/my-star" asset catalog image.
        static var myStar: UIKit.UIImage {
#if !os(watchOS)
            .init(resource: .Icons.myStar)
#else
            .init()
#endif
        }

        /// The "Icons/star" asset catalog image.
        static var star: UIKit.UIImage {
#if !os(watchOS)
            .init(resource: .Icons.star)
#else
            .init()
#endif
        }

    }

    /// The "my image" asset catalog image.
    static var my: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .my)
#else
        .init()
#endif
    }

    /// The "trail-" asset catalog image.
    static var trail: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .trail)
#else
        .init()
#endif
    }

    /// The "x" asset catalog image.
    static var x: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .x)
#else
        .init()
#endif
    }

}
#endif

// MARK: - Thinnable Asset Support -

@available(iOS 11.0, macOS 10.13, tvOS 11.0, *)
@available(watchOS, unavailable)
extension ColorResource {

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
@available(macOS 10.13, *)
@available(macCatalyst, unavailable)
extension AppKit.NSColor {

    private convenience init?(thinnableResource: ColorResource?) {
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
@available(iOS 11.0, tvOS 11.0, *)
@available(watchOS, unavailable)
extension UIKit.UIColor {

    private convenience init?(thinnableResource: ColorResource?) {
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
@available(iOS 13.0, macOS 10.15, tvOS 13.0, watchOS 6.0, *)
extension SwiftUI.Color {

    private init?(thinnableResource: ColorResource?) {
        if let resource = thinnableResource {
            self.init(resource)
        } else {
            return nil
        }
    }

}

@available(iOS 13.0, macOS 10.15, tvOS 13.0, watchOS 6.0, *)
extension SwiftUI.ShapeStyle where Self == SwiftUI.Color {

    private init?(thinnableResource: ColorResource?) {
        if let resource = thinnableResource {
            self.init(resource)
        } else {
            return nil
        }
    }

}
#endif

@available(iOS 11.0, macOS 10.7, tvOS 11.0, *)
@available(watchOS, unavailable)
extension ImageResource {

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
@available(macOS 10.7, *)
@available(macCatalyst, unavailable)
extension AppKit.NSImage {

    private convenience init?(thinnableResource: ImageResource?) {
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
@available(iOS 11.0, tvOS 11.0, *)
@available(watchOS, unavailable)
extension UIKit.UIImage {

    private convenience init?(thinnableResource: ImageResource?) {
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

// MARK: - Backwards Deployment Support -

/// A color resource.
struct ColorResource: Swift.Hashable, Swift.Sendable {

    /// An asset catalog color resource name.
    fileprivate let name: Swift.String

    /// An asset catalog color resource bundle.
    fileprivate let bundle: Foundation.Bundle

    /// Initialize a `ColorResource` with `name` and `bundle`.
    init(name: Swift.String, bundle: Foundation.Bundle) {
        self.name = name
        self.bundle = bundle
    }

}

/// An image resource.
struct ImageResource: Swift.Hashable, Swift.Sendable {

    /// An asset catalog image resource name.
    fileprivate let name: Swift.String

    /// An asset catalog image resource bundle.
    fileprivate let bundle: Foundation.Bundle

    /// Initialize an `ImageResource` with `name` and `bundle`.
    init(name: Swift.String, bundle: Foundation.Bundle) {
        self.name = name
        self.bundle = bundle
    }

}

#if canImport(AppKit)
@available(macOS 10.13, *)
@available(macCatalyst, unavailable)
extension AppKit.NSColor {

    /// Initialize a `NSColor` with a color resource.
    convenience init(resource: ColorResource) {
        self.init(named: NSColor.Name(resource.name), bundle: resource.bundle)!
    }

}

protocol _ACResourceInitProtocol {}
extension AppKit.NSImage: _ACResourceInitProtocol {}

@available(macOS 10.7, *)
@available(macCatalyst, unavailable)
extension _ACResourceInitProtocol {

    /// Initialize a `NSImage` with an image resource.
    init(resource: ImageResource) {
        self = resource.bundle.image(forResource: NSImage.Name(resource.name))! as! Self
    }

}
#endif

#if canImport(UIKit)
@available(iOS 11.0, tvOS 11.0, *)
@available(watchOS, unavailable)
extension UIKit.UIColor {

    /// Initialize a `UIColor` with a color resource.
    convenience init(resource: ColorResource) {
#if !os(watchOS)
        self.init(named: resource.name, in: resource.bundle, compatibleWith: nil)!
#else
        self.init()
#endif
    }

}

@available(iOS 11.0, tvOS 11.0, *)
@available(watchOS, unavailable)
extension UIKit.UIImage {

    /// Initialize a `UIImage` with an image resource.
    convenience init(resource: ImageResource) {
#if !os(watchOS)
        self.init(named: resource.name, in: resource.bundle, compatibleWith: nil)!
#else
        self.init()
#endif
    }

}
#endif

#if canImport(SwiftUI)
@available(iOS 13.0, macOS 10.15, tvOS 13.0, watchOS 6.0, *)
extension SwiftUI.Color {

    /// Initialize a `Color` with a color resource.
    init(_ resource: ColorResource) {
        self.init(resource.name, bundle: resource.bundle)
    }

}

@available(iOS 13.0, macOS 10.15, tvOS 13.0, watchOS 6.0, *)
extension SwiftUI.Image {

    /// Initialize an `Image` with an image resource.
    init(_ resource: ImageResource) {
        self.init(resource.name, bundle: resource.bundle)
    }

}
#endif