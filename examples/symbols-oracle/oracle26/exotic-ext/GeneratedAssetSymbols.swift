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

    /// The "Éa" asset catalog image.
    static var éa: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .éa)
#else
        .init()
#endif
    }

    /// The "Ê" asset catalog image.
    static var Ê: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .Ê)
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

    /// The "emoji😀" asset catalog image.
    static var emoji: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .emoji)
#else
        .init()
#endif
    }

    /// The "é" asset catalog image.
    static var é: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .é)
#else
        .init()
#endif
    }

    /// The "éx" asset catalog image.
    static var éx: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .éx)
#else
        .init()
#endif
    }

    /// The "ñandú" asset catalog image.
    static var ñandú: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .ñandú)
#else
        .init()
#endif
    }

    /// The "ß" asset catalog image.
    static var ß: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .ß)
#else
        .init()
#endif
    }

    /// The "日本" asset catalog image.
    static var 日本: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .日本)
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

    /// The "Éa" asset catalog image.
    static var éa: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .éa)
#else
        .init()
#endif
    }

    /// The "Ê" asset catalog image.
    static var Ê: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .Ê)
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

    /// The "emoji😀" asset catalog image.
    static var emoji: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .emoji)
#else
        .init()
#endif
    }

    /// The "é" asset catalog image.
    static var é: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .é)
#else
        .init()
#endif
    }

    /// The "éx" asset catalog image.
    static var éx: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .éx)
#else
        .init()
#endif
    }

    /// The "ñandú" asset catalog image.
    static var ñandú: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .ñandú)
#else
        .init()
#endif
    }

    /// The "ß" asset catalog image.
    static var ß: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .ß)
#else
        .init()
#endif
    }

    /// The "日本" asset catalog image.
    static var 日本: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .日本)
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

