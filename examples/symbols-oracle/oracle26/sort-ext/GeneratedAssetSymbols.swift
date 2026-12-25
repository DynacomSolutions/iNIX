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

// MARK: - Color Symbol Extensions -

#if canImport(AppKit)
@available(macOS 14.0, *)
@available(macCatalyst, unavailable)
extension AppKit.NSColor {

    /// The "-d" asset catalog color.
    static var d: AppKit.NSColor {
#if !targetEnvironment(macCatalyst)
        .init(resource: .d)
#else
        .init()
#endif
    }

    /// The "0" asset catalog color.
    static var _0: AppKit.NSColor {
#if !targetEnvironment(macCatalyst)
        .init(resource: ._0)
#else
        .init()
#endif
    }

    /// The "9" asset catalog color.
    static var _9: AppKit.NSColor {
#if !targetEnvironment(macCatalyst)
        .init(resource: ._9)
#else
        .init()
#endif
    }

    /// The "A1" asset catalog color.
    static var A_1: AppKit.NSColor {
#if !targetEnvironment(macCatalyst)
        .init(resource: .A_1)
#else
        .init()
#endif
    }

    /// The "AB" asset catalog color.
    static var AB: AppKit.NSColor {
#if !targetEnvironment(macCatalyst)
        .init(resource: .AB)
#else
        .init()
#endif
    }

    /// The "B" asset catalog color.
    static var B: AppKit.NSColor {
#if !targetEnvironment(macCatalyst)
        .init(resource: .B)
#else
        .init()
#endif
    }

    /// The "Under" asset catalog color.
    static var under: AppKit.NSColor {
#if !targetEnvironment(macCatalyst)
        .init(resource: .under)
#else
        .init()
#endif
    }

    /// The "Z" asset catalog color.
    static var Z: AppKit.NSColor {
#if !targetEnvironment(macCatalyst)
        .init(resource: .Z)
#else
        .init()
#endif
    }

    /// The "_u" asset catalog color.
    static var u: AppKit.NSColor {
#if !targetEnvironment(macCatalyst)
        .init(resource: .u)
#else
        .init()
#endif
    }

    /// The "a" asset catalog color.
    static var a: AppKit.NSColor {
#if !targetEnvironment(macCatalyst)
        .init(resource: .a)
#else
        .init()
#endif
    }

    /// The "a b" asset catalog color.
    static var aB: AppKit.NSColor {
#if !targetEnvironment(macCatalyst)
        .init(resource: .aB)
#else
        .init()
#endif
    }

    /// The "a10" asset catalog color.
    static var a10: AppKit.NSColor {
#if !targetEnvironment(macCatalyst)
        .init(resource: .a10)
#else
        .init()
#endif
    }

    /// The "a2" asset catalog color.
    static var a2: AppKit.NSColor {
#if !targetEnvironment(macCatalyst)
        .init(resource: .a2)
#else
        .init()
#endif
    }

    /// The "e" asset catalog color.
    static var e: AppKit.NSColor {
#if !targetEnvironment(macCatalyst)
        .init(resource: .e)
#else
        .init()
#endif
    }

    /// The "f" asset catalog color.
    static var f: AppKit.NSColor {
#if !targetEnvironment(macCatalyst)
        .init(resource: .f)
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

    /// The "-d" asset catalog color.
    static var d: UIKit.UIColor {
#if !os(watchOS)
        .init(resource: .d)
#else
        .init()
#endif
    }

    /// The "0" asset catalog color.
    static var _0: UIKit.UIColor {
#if !os(watchOS)
        .init(resource: ._0)
#else
        .init()
#endif
    }

    /// The "9" asset catalog color.
    static var _9: UIKit.UIColor {
#if !os(watchOS)
        .init(resource: ._9)
#else
        .init()
#endif
    }

    /// The "A1" asset catalog color.
    static var A_1: UIKit.UIColor {
#if !os(watchOS)
        .init(resource: .A_1)
#else
        .init()
#endif
    }

    /// The "AB" asset catalog color.
    static var AB: UIKit.UIColor {
#if !os(watchOS)
        .init(resource: .AB)
#else
        .init()
#endif
    }

    /// The "B" asset catalog color.
    static var B: UIKit.UIColor {
#if !os(watchOS)
        .init(resource: .B)
#else
        .init()
#endif
    }

    /// The "Under" asset catalog color.
    static var under: UIKit.UIColor {
#if !os(watchOS)
        .init(resource: .under)
#else
        .init()
#endif
    }

    /// The "Z" asset catalog color.
    static var Z: UIKit.UIColor {
#if !os(watchOS)
        .init(resource: .Z)
#else
        .init()
#endif
    }

    /// The "_u" asset catalog color.
    static var u: UIKit.UIColor {
#if !os(watchOS)
        .init(resource: .u)
#else
        .init()
#endif
    }

    /// The "a" asset catalog color.
    static var a: UIKit.UIColor {
#if !os(watchOS)
        .init(resource: .a)
#else
        .init()
#endif
    }

    /// The "a b" asset catalog color.
    static var aB: UIKit.UIColor {
#if !os(watchOS)
        .init(resource: .aB)
#else
        .init()
#endif
    }

    /// The "a10" asset catalog color.
    static var a10: UIKit.UIColor {
#if !os(watchOS)
        .init(resource: .a10)
#else
        .init()
#endif
    }

    /// The "a2" asset catalog color.
    static var a2: UIKit.UIColor {
#if !os(watchOS)
        .init(resource: .a2)
#else
        .init()
#endif
    }

    /// The "e" asset catalog color.
    static var e: UIKit.UIColor {
#if !os(watchOS)
        .init(resource: .e)
#else
        .init()
#endif
    }

    /// The "f" asset catalog color.
    static var f: UIKit.UIColor {
#if !os(watchOS)
        .init(resource: .f)
#else
        .init()
#endif
    }

}
#endif

#if canImport(SwiftUI)
@available(iOS 17.0, macOS 14.0, tvOS 17.0, watchOS 10.0, *)
extension SwiftUI.Color {

    /// The "-d" asset catalog color.
    static var d: SwiftUI.Color { .init(.d) }

    /// The "0" asset catalog color.
    static var _0: SwiftUI.Color { .init(._0) }

    /// The "9" asset catalog color.
    static var _9: SwiftUI.Color { .init(._9) }

    /// The "A1" asset catalog color.
    static var A_1: SwiftUI.Color { .init(.A_1) }

    /// The "AB" asset catalog color.
    static var AB: SwiftUI.Color { .init(.AB) }

    /// The "B" asset catalog color.
    static var B: SwiftUI.Color { .init(.B) }

    /// The "Under" asset catalog color.
    static var under: SwiftUI.Color { .init(.under) }

    /// The "Z" asset catalog color.
    static var Z: SwiftUI.Color { .init(.Z) }

    /// The "_u" asset catalog color.
    static var u: SwiftUI.Color { .init(.u) }

    /// The "a" asset catalog color.
    static var a: SwiftUI.Color { .init(.a) }

    /// The "a b" asset catalog color.
    static var aB: SwiftUI.Color { .init(.aB) }

    /// The "a10" asset catalog color.
    static var a10: SwiftUI.Color { .init(.a10) }

    /// The "a2" asset catalog color.
    static var a2: SwiftUI.Color { .init(.a2) }

    /// The "e" asset catalog color.
    static var e: SwiftUI.Color { .init(.e) }

    /// The "f" asset catalog color.
    static var f: SwiftUI.Color { .init(.f) }

}

@available(iOS 17.0, macOS 14.0, tvOS 17.0, watchOS 10.0, *)
extension SwiftUI.ShapeStyle where Self == SwiftUI.Color {

    /// The "-d" asset catalog color.
    static var d: SwiftUI.Color { .init(.d) }

    /// The "0" asset catalog color.
    static var _0: SwiftUI.Color { .init(._0) }

    /// The "9" asset catalog color.
    static var _9: SwiftUI.Color { .init(._9) }

    /// The "A1" asset catalog color.
    static var A_1: SwiftUI.Color { .init(.A_1) }

    /// The "AB" asset catalog color.
    static var AB: SwiftUI.Color { .init(.AB) }

    /// The "B" asset catalog color.
    static var B: SwiftUI.Color { .init(.B) }

    /// The "Under" asset catalog color.
    static var under: SwiftUI.Color { .init(.under) }

    /// The "Z" asset catalog color.
    static var Z: SwiftUI.Color { .init(.Z) }

    /// The "_u" asset catalog color.
    static var u: SwiftUI.Color { .init(.u) }

    /// The "a" asset catalog color.
    static var a: SwiftUI.Color { .init(.a) }

    /// The "a b" asset catalog color.
    static var aB: SwiftUI.Color { .init(.aB) }

    /// The "a10" asset catalog color.
    static var a10: SwiftUI.Color { .init(.a10) }

    /// The "a2" asset catalog color.
    static var a2: SwiftUI.Color { .init(.a2) }

    /// The "e" asset catalog color.
    static var e: SwiftUI.Color { .init(.e) }

    /// The "f" asset catalog color.
    static var f: SwiftUI.Color { .init(.f) }

}
#endif

// MARK: - Image Symbol Extensions -

#if canImport(AppKit)
@available(macOS 14.0, *)
@available(macCatalyst, unavailable)
extension AppKit.NSImage {

    /// The "-d" asset catalog image.
    static var d: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .d)
#else
        .init()
#endif
    }

    /// The "0" asset catalog image.
    static var _0: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: ._0)
#else
        .init()
#endif
    }

    /// The "9" asset catalog image.
    static var _9: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: ._9)
#else
        .init()
#endif
    }

    /// The "A1" asset catalog image.
    static var A_1: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .A_1)
#else
        .init()
#endif
    }

    /// The "AB" asset catalog image.
    static var AB: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .AB)
#else
        .init()
#endif
    }

    /// The "B" asset catalog image.
    static var B: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .B)
#else
        .init()
#endif
    }

    /// The "Under" asset catalog image.
    static var under: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .under)
#else
        .init()
#endif
    }

    /// The "Z" asset catalog image.
    static var Z: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .Z)
#else
        .init()
#endif
    }

    /// The "_u" asset catalog image.
    static var u: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .u)
#else
        .init()
#endif
    }

    /// The "a" asset catalog image.
    static var a: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .a)
#else
        .init()
#endif
    }

    /// The "a b" asset catalog image.
    static var aB: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .aB)
#else
        .init()
#endif
    }

    /// The "a10" asset catalog image.
    static var a10: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .a10)
#else
        .init()
#endif
    }

    /// The "a2" asset catalog image.
    static var a2: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .a2)
#else
        .init()
#endif
    }

    /// The "e" asset catalog image.
    static var e: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .e)
#else
        .init()
#endif
    }

    /// The "f" asset catalog image.
    static var f: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .f)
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

    /// The "-d" asset catalog image.
    static var d: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .d)
#else
        .init()
#endif
    }

    /// The "0" asset catalog image.
    static var _0: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: ._0)
#else
        .init()
#endif
    }

    /// The "9" asset catalog image.
    static var _9: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: ._9)
#else
        .init()
#endif
    }

    /// The "A1" asset catalog image.
    static var A_1: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .A_1)
#else
        .init()
#endif
    }

    /// The "AB" asset catalog image.
    static var AB: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .AB)
#else
        .init()
#endif
    }

    /// The "B" asset catalog image.
    static var B: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .B)
#else
        .init()
#endif
    }

    /// The "Under" asset catalog image.
    static var under: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .under)
#else
        .init()
#endif
    }

    /// The "Z" asset catalog image.
    static var Z: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .Z)
#else
        .init()
#endif
    }

    /// The "_u" asset catalog image.
    static var u: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .u)
#else
        .init()
#endif
    }

    /// The "a" asset catalog image.
    static var a: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .a)
#else
        .init()
#endif
    }

    /// The "a b" asset catalog image.
    static var aB: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .aB)
#else
        .init()
#endif
    }

    /// The "a10" asset catalog image.
    static var a10: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .a10)
#else
        .init()
#endif
    }

    /// The "a2" asset catalog image.
    static var a2: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .a2)
#else
        .init()
#endif
    }

    /// The "e" asset catalog image.
    static var e: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .e)
#else
        .init()
#endif
    }

    /// The "f" asset catalog image.
    static var f: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .f)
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

