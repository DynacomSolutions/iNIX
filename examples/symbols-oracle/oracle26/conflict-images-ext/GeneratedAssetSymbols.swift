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

    /// The "action" asset catalog image resource.
    static let action = DeveloperToolsSupport.ImageResource(name: "action", bundle: resourceBundle)

    /// The "actions" asset catalog image resource.
    static let actions = DeveloperToolsSupport.ImageResource(name: "actions", bundle: resourceBundle)

    /// The "add" asset catalog image resource.
    static let add = DeveloperToolsSupport.ImageResource(name: "add", bundle: resourceBundle)

    /// The "bookmarksTemplate" asset catalog image resource.
    static let bookmarksTemplate = DeveloperToolsSupport.ImageResource(name: "bookmarksTemplate", bundle: resourceBundle)

    /// The "caution" asset catalog image resource.
    static let caution = DeveloperToolsSupport.ImageResource(name: "caution", bundle: resourceBundle)

    /// The "cgImage" asset catalog image resource.
    static let cg = DeveloperToolsSupport.ImageResource(name: "cgImage", bundle: resourceBundle)

    /// The "checkmark" asset catalog image resource.
    static let checkmark = DeveloperToolsSupport.ImageResource(name: "checkmark", bundle: resourceBundle)

    /// The "computer" asset catalog image resource.
    static let computer = DeveloperToolsSupport.ImageResource(name: "computer", bundle: resourceBundle)

    /// The "folder" asset catalog image resource.
    static let folder = DeveloperToolsSupport.ImageResource(name: "folder", bundle: resourceBundle)

    /// The "home" asset catalog image resource.
    static let home = DeveloperToolsSupport.ImageResource(name: "home", bundle: resourceBundle)

    /// The "image" asset catalog image resource.
    static let image = DeveloperToolsSupport.ImageResource(name: "image", bundle: resourceBundle)

    /// The "info" asset catalog image resource.
    static let info = DeveloperToolsSupport.ImageResource(name: "info", bundle: resourceBundle)

    /// The "init" asset catalog image resource.
    static let `init` = DeveloperToolsSupport.ImageResource(name: "init", bundle: resourceBundle)

    /// The "name" asset catalog image resource.
    static let name = DeveloperToolsSupport.ImageResource(name: "name", bundle: resourceBundle)

    /// The "network" asset catalog image resource.
    static let network = DeveloperToolsSupport.ImageResource(name: "network", bundle: resourceBundle)

    /// The "remove" asset catalog image resource.
    static let remove = DeveloperToolsSupport.ImageResource(name: "remove", bundle: resourceBundle)

    /// The "scale" asset catalog image resource.
    static let scale = DeveloperToolsSupport.ImageResource(name: "scale", bundle: resourceBundle)

    /// The "share" asset catalog image resource.
    static let share = DeveloperToolsSupport.ImageResource(name: "share", bundle: resourceBundle)

    /// The "size" asset catalog image resource.
    static let size = DeveloperToolsSupport.ImageResource(name: "size", bundle: resourceBundle)

    /// The "strokedCheckmark" asset catalog image resource.
    static let strokedCheckmark = DeveloperToolsSupport.ImageResource(name: "strokedCheckmark", bundle: resourceBundle)

    /// The "user" asset catalog image resource.
    static let user = DeveloperToolsSupport.ImageResource(name: "user", bundle: resourceBundle)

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

    /// The "action" asset catalog image.
    static var action: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .action)
#else
        .init()
#endif
    }

    /// The "actions" asset catalog image.
    static var actions: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .actions)
#else
        .init()
#endif
    }

    /// The "add" asset catalog image.
    static var add: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .add)
#else
        .init()
#endif
    }

    /// The "bookmarksTemplate" asset catalog image.
    static var bookmarksTemplate: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .bookmarksTemplate)
#else
        .init()
#endif
    }

    /// The "caution" asset catalog image.
    static var caution: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .caution)
#else
        .init()
#endif
    }

    /// The "cgImage" asset catalog image.
    static var cg: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .cg)
#else
        .init()
#endif
    }

    /// The "checkmark" asset catalog image.
    static var checkmark: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .checkmark)
#else
        .init()
#endif
    }

    /// The "computer" asset catalog image.
    static var computer: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .computer)
#else
        .init()
#endif
    }

    /// The "folder" asset catalog image.
    static var folder: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .folder)
#else
        .init()
#endif
    }

    /// The "home" asset catalog image.
    static var home: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .home)
#else
        .init()
#endif
    }

    /// The "image" asset catalog image.
    static var image: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .image)
#else
        .init()
#endif
    }

    /// The "info" asset catalog image.
    static var info: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .info)
#else
        .init()
#endif
    }

    /// The "init" asset catalog image.
    static var `init`: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .`init`)
#else
        .init()
#endif
    }

    /// The "name" asset catalog image.
    static var name: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .name)
#else
        .init()
#endif
    }

    /// The "network" asset catalog image.
    static var network: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .network)
#else
        .init()
#endif
    }

    /// The "remove" asset catalog image.
    static var remove: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .remove)
#else
        .init()
#endif
    }

    /// The "scale" asset catalog image.
    static var scale: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .scale)
#else
        .init()
#endif
    }

    /// The "share" asset catalog image.
    static var share: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .share)
#else
        .init()
#endif
    }

    /// The "size" asset catalog image.
    static var size: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .size)
#else
        .init()
#endif
    }

    /// The "strokedCheckmark" asset catalog image.
    static var strokedCheckmark: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .strokedCheckmark)
#else
        .init()
#endif
    }

    /// The "user" asset catalog image.
    static var user: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .user)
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

    /// The "action" asset catalog image.
    static var action: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .action)
#else
        .init()
#endif
    }

    #warning("The \"actions\" image asset name resolves to a conflicting UIImage symbol \"actions\". Try renaming the asset.")

    #warning("The \"add\" image asset name resolves to a conflicting UIImage symbol \"add\". Try renaming the asset.")

    /// The "bookmarksTemplate" asset catalog image.
    static var bookmarksTemplate: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .bookmarksTemplate)
#else
        .init()
#endif
    }

    /// The "caution" asset catalog image.
    static var caution: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .caution)
#else
        .init()
#endif
    }

    /// The "cgImage" asset catalog image.
    static var cg: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .cg)
#else
        .init()
#endif
    }

    #warning("The \"checkmark\" image asset name resolves to a conflicting UIImage symbol \"checkmark\". Try renaming the asset.")

    /// The "computer" asset catalog image.
    static var computer: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .computer)
#else
        .init()
#endif
    }

    /// The "folder" asset catalog image.
    static var folder: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .folder)
#else
        .init()
#endif
    }

    /// The "home" asset catalog image.
    static var home: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .home)
#else
        .init()
#endif
    }

    /// The "image" asset catalog image.
    static var image: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .image)
#else
        .init()
#endif
    }

    /// The "info" asset catalog image.
    static var info: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .info)
#else
        .init()
#endif
    }

    /// The "init" asset catalog image.
    static var `init`: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .`init`)
#else
        .init()
#endif
    }

    /// The "name" asset catalog image.
    static var name: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .name)
#else
        .init()
#endif
    }

    /// The "network" asset catalog image.
    static var network: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .network)
#else
        .init()
#endif
    }

    #warning("The \"remove\" image asset name resolves to a conflicting UIImage symbol \"remove\". Try renaming the asset.")

    /// The "scale" asset catalog image.
    static var scale: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .scale)
#else
        .init()
#endif
    }

    /// The "share" asset catalog image.
    static var share: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .share)
#else
        .init()
#endif
    }

    /// The "size" asset catalog image.
    static var size: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .size)
#else
        .init()
#endif
    }

    #warning("The \"strokedCheckmark\" image asset name resolves to a conflicting UIImage symbol \"strokedCheckmark\". Try renaming the asset.")

    /// The "user" asset catalog image.
    static var user: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .user)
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

