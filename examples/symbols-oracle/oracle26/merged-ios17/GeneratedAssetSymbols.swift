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

    /// The "1st colour" asset catalog color resource.
    static let _1StColour = DeveloperToolsSupport.ColorResource(name: "1st colour", bundle: resourceBundle)

    /// The "AccentColor" asset catalog color resource.
    static let accent = DeveloperToolsSupport.ColorResource(name: "AccentColor", bundle: resourceBundle)

    /// The "Brand" asset catalog color resource.
    static let brand = DeveloperToolsSupport.ColorResource(name: "Brand", bundle: resourceBundle)

    /// The "Label Color" asset catalog color resource.
    static let label = DeveloperToolsSupport.ColorResource(name: "Label Color", bundle: resourceBundle)

    /// The "Tint" asset catalog color resource.
    static let tint = DeveloperToolsSupport.ColorResource(name: "Tint", bundle: resourceBundle)

    /// The "accent-teal" asset catalog color resource.
    static let accentTeal = DeveloperToolsSupport.ColorResource(name: "accent-teal", bundle: resourceBundle)

    /// The "groupedColour" asset catalog color resource.
    static let groupedColour = DeveloperToolsSupport.ColorResource(name: "groupedColour", bundle: resourceBundle)

    /// The "lower" asset catalog color resource.
    static let lower = DeveloperToolsSupport.ColorResource(name: "lower", bundle: resourceBundle)

    /// The "Icons" asset catalog resource namespace.
    enum Icons {

        /// The "Icons/tint" asset catalog color resource.
        static let tint = DeveloperToolsSupport.ColorResource(name: "Icons/tint", bundle: resourceBundle)

    }

}

// MARK: - Image Symbols -

@available(iOS 17.0, macOS 14.0, tvOS 17.0, watchOS 10.0, *)
extension DeveloperToolsSupport.ImageResource {

    /// The "-lead" asset catalog image resource.
    static let lead = DeveloperToolsSupport.ImageResource(name: "-lead", bundle: resourceBundle)

    /// The "2fast" asset catalog image resource.
    static let _2Fast = DeveloperToolsSupport.ImageResource(name: "2fast", bundle: resourceBundle)

    /// The "Dot.Name" asset catalog image resource.
    static let dotName = DeveloperToolsSupport.ImageResource(name: "Dot.Name", bundle: resourceBundle)

    /// The "Photo" asset catalog image resource.
    static let photo = DeveloperToolsSupport.ImageResource(name: "Photo", bundle: resourceBundle)

    /// The "Plain" asset catalog image resource.
    static let plain = DeveloperToolsSupport.ImageResource(name: "Plain", bundle: resourceBundle)

    /// The "UPPER" asset catalog image resource.
    static let UPPER = DeveloperToolsSupport.ImageResource(name: "UPPER", bundle: resourceBundle)

    /// The "URLImage" asset catalog image resource.
    static let URL = DeveloperToolsSupport.ImageResource(name: "URLImage", bundle: resourceBundle)

    /// The "Ünder" asset catalog image resource.
    static let ünder = DeveloperToolsSupport.ImageResource(name: "Ünder", bundle: resourceBundle)

    /// The "a--b" asset catalog image resource.
    static let aB = DeveloperToolsSupport.ImageResource(name: "a--b", bundle: resourceBundle)

    /// The "café" asset catalog image resource.
    static let café = DeveloperToolsSupport.ImageResource(name: "café", bundle: resourceBundle)

    /// The "class" asset catalog image resource.
    static let `class` = DeveloperToolsSupport.ImageResource(name: "class", bundle: resourceBundle)

    /// The "default" asset catalog image resource.
    static let `default` = DeveloperToolsSupport.ImageResource(name: "default", bundle: resourceBundle)

    /// The "grouped" asset catalog image resource.
    static let grouped = DeveloperToolsSupport.ImageResource(name: "grouped", bundle: resourceBundle)

    /// The "Mixed" asset catalog resource namespace.
    enum Mixed {

        /// The "Mixed/inner" asset catalog image resource.
        static let inner = DeveloperToolsSupport.ImageResource(name: "Mixed/inner", bundle: resourceBundle)

    }

    /// The "Icons" asset catalog resource namespace.
    enum Icons {

        /// The "Icons/Deep" asset catalog resource namespace.
        enum Deep {

            /// The "Icons/Deep/leaf" asset catalog image resource.
            static let leaf = DeveloperToolsSupport.ImageResource(name: "Icons/Deep/leaf", bundle: resourceBundle)

        }

        /// The "Icons/my-star" asset catalog image resource.
        static let myStar = DeveloperToolsSupport.ImageResource(name: "Icons/my-star", bundle: resourceBundle)

        /// The "Icons/star" asset catalog image resource.
        static let star = DeveloperToolsSupport.ImageResource(name: "Icons/star", bundle: resourceBundle)

    }

    /// The "my image" asset catalog image resource.
    static let my = DeveloperToolsSupport.ImageResource(name: "my image", bundle: resourceBundle)

    #warning("The \"my-image\" image asset name resolves to the symbol \"my\" which already exists. Try renaming the asset.")

    #warning("The \"my_image\" image asset name resolves to the symbol \"my\" which already exists. Try renaming the asset.")

    /// The "trail-" asset catalog image resource.
    static let trail = DeveloperToolsSupport.ImageResource(name: "trail-", bundle: resourceBundle)

    /// The "x" asset catalog image resource.
    static let x = DeveloperToolsSupport.ImageResource(name: "x", bundle: resourceBundle)

}

// MARK: - Color Symbol Extensions -

#if canImport(AppKit)
@available(macOS 14.0, *)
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

    /// The "Tint" asset catalog color.
    static var tint: AppKit.NSColor {
#if !targetEnvironment(macCatalyst)
        .init(resource: .tint)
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
@available(iOS 17.0, tvOS 17.0, *)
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

    /// The "Tint" asset catalog color.
    static var tint: UIKit.UIColor {
#if !os(watchOS)
        .init(resource: .tint)
#else
        .init()
#endif
    }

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
@available(iOS 17.0, macOS 14.0, tvOS 17.0, watchOS 10.0, *)
extension SwiftUI.Color {

    /// The "1st colour" asset catalog color.
    static var _1StColour: SwiftUI.Color { .init(._1StColour) }

    /// The "AccentColor" asset catalog color.
    static var accent: SwiftUI.Color { .init(.accent) }

    /// The "Brand" asset catalog color.
    static var brand: SwiftUI.Color { .init(.brand) }

    /// The "Label Color" asset catalog color.
    static var label: SwiftUI.Color { .init(.label) }

    /// The "Tint" asset catalog color.
    static var tint: SwiftUI.Color { .init(.tint) }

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

@available(iOS 17.0, macOS 14.0, tvOS 17.0, watchOS 10.0, *)
extension SwiftUI.ShapeStyle where Self == SwiftUI.Color {

    /// The "1st colour" asset catalog color.
    static var _1StColour: SwiftUI.Color { .init(._1StColour) }

    /// The "AccentColor" asset catalog color.
    static var accent: SwiftUI.Color { .init(.accent) }

    /// The "Brand" asset catalog color.
    static var brand: SwiftUI.Color { .init(.brand) }

    /// The "Label Color" asset catalog color.
    static var label: SwiftUI.Color { .init(.label) }

    /// The "Tint" asset catalog color.
    static var tint: SwiftUI.Color { .init(.tint) }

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
@available(macOS 14.0, *)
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

    /// The "Photo" asset catalog image.
    static var photo: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .photo)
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
@available(iOS 17.0, tvOS 17.0, *)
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

    /// The "Photo" asset catalog image.
    static var photo: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .photo)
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

