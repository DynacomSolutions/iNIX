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

    /// The "dupns" asset catalog resource namespace.
    enum Dupns {

        /// The "dupns/same" asset catalog color resource.
        static let same = DeveloperToolsSupport.ColorResource(name: "dupns/same", bundle: resourceBundle)

    }

    /// The "same" asset catalog color resource.
    static let same = DeveloperToolsSupport.ColorResource(name: "same", bundle: resourceBundle)

    /// The "mm" asset catalog resource namespace.
    enum Mm {

        /// The "mm/tone" asset catalog color resource.
        static let tone = DeveloperToolsSupport.ColorResource(name: "mm/tone", bundle: resourceBundle)

    }

}

// MARK: - Image Symbols -

@available(iOS 17.0, macOS 14.0, tvOS 17.0, watchOS 10.0, *)
extension DeveloperToolsSupport.ImageResource {

    /// The "Icons2" asset catalog resource namespace.
    enum Icons2 {

        /// The "Icons2/inside" asset catalog image resource.
        static let inside = DeveloperToolsSupport.ImageResource(name: "Icons2/inside", bundle: resourceBundle)

        /// The "Icons2/x3" asset catalog image resource.
        static let x3 = DeveloperToolsSupport.ImageResource(name: "Icons2/x3", bundle: resourceBundle)

    }

    /// The "Imagey" asset catalog resource namespace.
    enum Imagey {

        /// The "Imagey/ImageImage" asset catalog image resource.
        static let image = DeveloperToolsSupport.ImageResource(name: "Imagey/ImageImage", bundle: resourceBundle)

    }

    /// The "Plain" asset catalog resource namespace.
    enum Plain {

        /// The "Plain/Plain" asset catalog image resource.
        static let plain = DeveloperToolsSupport.ImageResource(name: "Plain/Plain", bundle: resourceBundle)

        /// The "Plain/init" asset catalog image resource.
        static let `init` = DeveloperToolsSupport.ImageResource(name: "Plain/init", bundle: resourceBundle)

    }

    /// The "zz" asset catalog resource namespace.
    enum Zz {

        /// The "zz/aa1" asset catalog image resource.
        static let aa1 = DeveloperToolsSupport.ImageResource(name: "zz/aa1", bundle: resourceBundle)

        /// The "zz/zleaf" asset catalog image resource.
        static let zleaf = DeveloperToolsSupport.ImageResource(name: "zz/zleaf", bundle: resourceBundle)

    }

    /// The "mm" asset catalog resource namespace.
    enum Mm {

        /// The "mm/Inner" asset catalog resource namespace.
        enum Inner {

            /// The "mm/Inner/b0" asset catalog image resource.
            static let b0 = DeveloperToolsSupport.ImageResource(name: "mm/Inner/b0", bundle: resourceBundle)

        }

        /// The "mm/m1" asset catalog image resource.
        static let m1 = DeveloperToolsSupport.ImageResource(name: "mm/m1", bundle: resourceBundle)

    }

    /// The "nsinplain" asset catalog resource namespace.
    enum Nsinplain {

        /// The "nsinplain/deep" asset catalog image resource.
        static let deep = DeveloperToolsSupport.ImageResource(name: "nsinplain/deep", bundle: resourceBundle)

    }

    /// The "inplain" asset catalog image resource.
    static let inplain = DeveloperToolsSupport.ImageResource(name: "inplain", bundle: resourceBundle)

    /// The "dupns" asset catalog resource namespace.
    enum Dupns {

        /// The "dupns/same" asset catalog image resource.
        static let same = DeveloperToolsSupport.ImageResource(name: "dupns/same", bundle: resourceBundle)

    }

    /// The "same" asset catalog image resource.
    static let same = DeveloperToolsSupport.ImageResource(name: "same", bundle: resourceBundle)

    /// The "Foo-Bar" asset catalog resource namespace.
    enum FooBar {

        /// The "Foo-Bar/x1" asset catalog image resource.
        static let x1 = DeveloperToolsSupport.ImageResource(name: "Foo-Bar/x1", bundle: resourceBundle)

    }

    #warning("The \"foo bar\" namespace resolves to the symbol \"FooBar\" which already exists. Try renaming the namespace.")

    /// The "123" asset catalog resource namespace.
    enum _123 {

        /// The "123/x4" asset catalog image resource.
        static let x4 = DeveloperToolsSupport.ImageResource(name: "123/x4", bundle: resourceBundle)

    }

    /// The "class" asset catalog resource namespace.
    enum Class {

        /// The "class/x5" asset catalog image resource.
        static let x5 = DeveloperToolsSupport.ImageResource(name: "class/x5", bundle: resourceBundle)

    }

    /// The "Type" asset catalog resource namespace.
    enum `Type` {

        /// The "Type/x6" asset catalog image resource.
        static let x6 = DeveloperToolsSupport.ImageResource(name: "Type/x6", bundle: resourceBundle)

    }

    /// The "Self" asset catalog resource namespace.
    enum `Self` {

        /// The "Self/x7" asset catalog image resource.
        static let x7 = DeveloperToolsSupport.ImageResource(name: "Self/x7", bundle: resourceBundle)

    }

    /// The "AA" asset catalog resource namespace.
    enum AA {

        /// The "AA/zleaf2" asset catalog image resource.
        static let zleaf2 = DeveloperToolsSupport.ImageResource(name: "AA/zleaf2", bundle: resourceBundle)

    }

}

// MARK: - Color Symbol Extensions -

#if canImport(AppKit)
@available(macOS 14.0, *)
@available(macCatalyst, unavailable)
extension AppKit.NSColor {

    /// The "dupns" asset catalog resource namespace.
    enum Dupns {

        /// The "dupns/same" asset catalog color.
        static var same: AppKit.NSColor {
#if !targetEnvironment(macCatalyst)
            .init(resource: .Dupns.same)
#else
            .init()
#endif
        }

    }

    /// The "same" asset catalog color.
    static var same: AppKit.NSColor {
#if !targetEnvironment(macCatalyst)
        .init(resource: .same)
#else
        .init()
#endif
    }

    /// The "mm" asset catalog resource namespace.
    enum Mm {

        /// The "mm/tone" asset catalog color.
        static var tone: AppKit.NSColor {
#if !targetEnvironment(macCatalyst)
            .init(resource: .Mm.tone)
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

    /// The "dupns" asset catalog resource namespace.
    enum Dupns {

        /// The "dupns/same" asset catalog color.
        static var same: UIKit.UIColor {
#if !os(watchOS)
            .init(resource: .Dupns.same)
#else
            .init()
#endif
        }

    }

    /// The "same" asset catalog color.
    static var same: UIKit.UIColor {
#if !os(watchOS)
        .init(resource: .same)
#else
        .init()
#endif
    }

    /// The "mm" asset catalog resource namespace.
    enum Mm {

        /// The "mm/tone" asset catalog color.
        static var tone: UIKit.UIColor {
#if !os(watchOS)
            .init(resource: .Mm.tone)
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

    /// The "dupns" asset catalog resource namespace.
    enum Dupns {

        /// The "dupns/same" asset catalog color.
        static var same: SwiftUI.Color { .init(.Dupns.same) }

    }

    /// The "same" asset catalog color.
    static var same: SwiftUI.Color { .init(.same) }

    /// The "mm" asset catalog resource namespace.
    enum Mm {

        /// The "mm/tone" asset catalog color.
        static var tone: SwiftUI.Color { .init(.Mm.tone) }

    }

}

@available(iOS 17.0, macOS 14.0, tvOS 17.0, watchOS 10.0, *)
extension SwiftUI.ShapeStyle where Self == SwiftUI.Color {

    /// The "same" asset catalog color.
    static var same: SwiftUI.Color { .init(.same) }

}
#endif

// MARK: - Image Symbol Extensions -

#if canImport(AppKit)
@available(macOS 14.0, *)
@available(macCatalyst, unavailable)
extension AppKit.NSImage {

    /// The "Icons2" asset catalog resource namespace.
    enum Icons2 {

        /// The "Icons2/inside" asset catalog image.
        static var inside: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
            .init(resource: .Icons2.inside)
#else
            .init()
#endif
        }

        /// The "Icons2/x3" asset catalog image.
        static var x3: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
            .init(resource: .Icons2.x3)
#else
            .init()
#endif
        }

    }

    /// The "Imagey" asset catalog resource namespace.
    enum Imagey {

        /// The "Imagey/ImageImage" asset catalog image.
        static var image: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
            .init(resource: .Imagey.image)
#else
            .init()
#endif
        }

    }

    /// The "Plain" asset catalog resource namespace.
    enum Plain {

        /// The "Plain/Plain" asset catalog image.
        static var plain: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
            .init(resource: .Plain.plain)
#else
            .init()
#endif
        }

        /// The "Plain/init" asset catalog image.
        static var `init`: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
            .init(resource: .Plain.`init`)
#else
            .init()
#endif
        }

    }

    /// The "zz" asset catalog resource namespace.
    enum Zz {

        /// The "zz/aa1" asset catalog image.
        static var aa1: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
            .init(resource: .Zz.aa1)
#else
            .init()
#endif
        }

        /// The "zz/zleaf" asset catalog image.
        static var zleaf: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
            .init(resource: .Zz.zleaf)
#else
            .init()
#endif
        }

    }

    /// The "mm" asset catalog resource namespace.
    enum Mm {

        /// The "mm/Inner" asset catalog resource namespace.
        enum Inner {

            /// The "mm/Inner/b0" asset catalog image.
            static var b0: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
                .init(resource: .Mm.Inner.b0)
#else
                .init()
#endif
            }

        }

        /// The "mm/m1" asset catalog image.
        static var m1: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
            .init(resource: .Mm.m1)
#else
            .init()
#endif
        }

    }

    /// The "nsinplain" asset catalog resource namespace.
    enum Nsinplain {

        /// The "nsinplain/deep" asset catalog image.
        static var deep: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
            .init(resource: .Nsinplain.deep)
#else
            .init()
#endif
        }

    }

    /// The "inplain" asset catalog image.
    static var inplain: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .inplain)
#else
        .init()
#endif
    }

    /// The "dupns" asset catalog resource namespace.
    enum Dupns {

        /// The "dupns/same" asset catalog image.
        static var same: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
            .init(resource: .Dupns.same)
#else
            .init()
#endif
        }

    }

    /// The "same" asset catalog image.
    static var same: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .same)
#else
        .init()
#endif
    }

    /// The "Foo-Bar" asset catalog resource namespace.
    enum FooBar {

        /// The "Foo-Bar/x1" asset catalog image.
        static var x1: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
            .init(resource: .FooBar.x1)
#else
            .init()
#endif
        }

    }

    #warning("The \"foo bar\" namespace resolves to the symbol \"FooBar\" which already exists. Try renaming the namespace.")

    /// The "123" asset catalog resource namespace.
    enum _123 {

        /// The "123/x4" asset catalog image.
        static var x4: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
            .init(resource: ._123.x4)
#else
            .init()
#endif
        }

    }

    /// The "class" asset catalog resource namespace.
    enum Class {

        /// The "class/x5" asset catalog image.
        static var x5: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
            .init(resource: .Class.x5)
#else
            .init()
#endif
        }

    }

    /// The "Type" asset catalog resource namespace.
    enum `Type` {

        /// The "Type/x6" asset catalog image.
        static var x6: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
            .init(resource: .`Type`.x6)
#else
            .init()
#endif
        }

    }

    /// The "Self" asset catalog resource namespace.
    enum `Self` {

        /// The "Self/x7" asset catalog image.
        static var x7: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
            .init(resource: .`Self`.x7)
#else
            .init()
#endif
        }

    }

    /// The "AA" asset catalog resource namespace.
    enum AA {

        /// The "AA/zleaf2" asset catalog image.
        static var zleaf2: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
            .init(resource: .AA.zleaf2)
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
extension UIKit.UIImage {

    /// The "Icons2" asset catalog resource namespace.
    enum Icons2 {

        /// The "Icons2/inside" asset catalog image.
        static var inside: UIKit.UIImage {
#if !os(watchOS)
            .init(resource: .Icons2.inside)
#else
            .init()
#endif
        }

        /// The "Icons2/x3" asset catalog image.
        static var x3: UIKit.UIImage {
#if !os(watchOS)
            .init(resource: .Icons2.x3)
#else
            .init()
#endif
        }

    }

    /// The "Imagey" asset catalog resource namespace.
    enum Imagey {

        /// The "Imagey/ImageImage" asset catalog image.
        static var image: UIKit.UIImage {
#if !os(watchOS)
            .init(resource: .Imagey.image)
#else
            .init()
#endif
        }

    }

    /// The "Plain" asset catalog resource namespace.
    enum Plain {

        /// The "Plain/Plain" asset catalog image.
        static var plain: UIKit.UIImage {
#if !os(watchOS)
            .init(resource: .Plain.plain)
#else
            .init()
#endif
        }

        /// The "Plain/init" asset catalog image.
        static var `init`: UIKit.UIImage {
#if !os(watchOS)
            .init(resource: .Plain.`init`)
#else
            .init()
#endif
        }

    }

    /// The "zz" asset catalog resource namespace.
    enum Zz {

        /// The "zz/aa1" asset catalog image.
        static var aa1: UIKit.UIImage {
#if !os(watchOS)
            .init(resource: .Zz.aa1)
#else
            .init()
#endif
        }

        /// The "zz/zleaf" asset catalog image.
        static var zleaf: UIKit.UIImage {
#if !os(watchOS)
            .init(resource: .Zz.zleaf)
#else
            .init()
#endif
        }

    }

    /// The "mm" asset catalog resource namespace.
    enum Mm {

        /// The "mm/Inner" asset catalog resource namespace.
        enum Inner {

            /// The "mm/Inner/b0" asset catalog image.
            static var b0: UIKit.UIImage {
#if !os(watchOS)
                .init(resource: .Mm.Inner.b0)
#else
                .init()
#endif
            }

        }

        /// The "mm/m1" asset catalog image.
        static var m1: UIKit.UIImage {
#if !os(watchOS)
            .init(resource: .Mm.m1)
#else
            .init()
#endif
        }

    }

    /// The "nsinplain" asset catalog resource namespace.
    enum Nsinplain {

        /// The "nsinplain/deep" asset catalog image.
        static var deep: UIKit.UIImage {
#if !os(watchOS)
            .init(resource: .Nsinplain.deep)
#else
            .init()
#endif
        }

    }

    /// The "inplain" asset catalog image.
    static var inplain: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .inplain)
#else
        .init()
#endif
    }

    /// The "dupns" asset catalog resource namespace.
    enum Dupns {

        /// The "dupns/same" asset catalog image.
        static var same: UIKit.UIImage {
#if !os(watchOS)
            .init(resource: .Dupns.same)
#else
            .init()
#endif
        }

    }

    /// The "same" asset catalog image.
    static var same: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .same)
#else
        .init()
#endif
    }

    /// The "Foo-Bar" asset catalog resource namespace.
    enum FooBar {

        /// The "Foo-Bar/x1" asset catalog image.
        static var x1: UIKit.UIImage {
#if !os(watchOS)
            .init(resource: .FooBar.x1)
#else
            .init()
#endif
        }

    }

    #warning("The \"foo bar\" namespace resolves to the symbol \"FooBar\" which already exists. Try renaming the namespace.")

    /// The "123" asset catalog resource namespace.
    enum _123 {

        /// The "123/x4" asset catalog image.
        static var x4: UIKit.UIImage {
#if !os(watchOS)
            .init(resource: ._123.x4)
#else
            .init()
#endif
        }

    }

    /// The "class" asset catalog resource namespace.
    enum Class {

        /// The "class/x5" asset catalog image.
        static var x5: UIKit.UIImage {
#if !os(watchOS)
            .init(resource: .Class.x5)
#else
            .init()
#endif
        }

    }

    /// The "Type" asset catalog resource namespace.
    enum `Type` {

        /// The "Type/x6" asset catalog image.
        static var x6: UIKit.UIImage {
#if !os(watchOS)
            .init(resource: .`Type`.x6)
#else
            .init()
#endif
        }

    }

    /// The "Self" asset catalog resource namespace.
    enum `Self` {

        /// The "Self/x7" asset catalog image.
        static var x7: UIKit.UIImage {
#if !os(watchOS)
            .init(resource: .`Self`.x7)
#else
            .init()
#endif
        }

    }

    /// The "AA" asset catalog resource namespace.
    enum AA {

        /// The "AA/zleaf2" asset catalog image.
        static var zleaf2: UIKit.UIImage {
#if !os(watchOS)
            .init(resource: .AA.zleaf2)
#else
            .init()
#endif
        }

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

