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

    /// The "accentColor" asset catalog color resource.
    static let accent = DeveloperToolsSupport.ColorResource(name: "accentColor", bundle: resourceBundle)

    /// The "black" asset catalog color resource.
    static let black = DeveloperToolsSupport.ColorResource(name: "black", bundle: resourceBundle)

    /// The "blue" asset catalog color resource.
    static let blue = DeveloperToolsSupport.ColorResource(name: "blue", bundle: resourceBundle)

    /// The "brown" asset catalog color resource.
    static let brown = DeveloperToolsSupport.ColorResource(name: "brown", bundle: resourceBundle)

    /// The "clear" asset catalog color resource.
    static let clear = DeveloperToolsSupport.ColorResource(name: "clear", bundle: resourceBundle)

    /// The "controlColor" asset catalog color resource.
    static let control = DeveloperToolsSupport.ColorResource(name: "controlColor", bundle: resourceBundle)

    /// The "cyan" asset catalog color resource.
    static let cyan = DeveloperToolsSupport.ColorResource(name: "cyan", bundle: resourceBundle)

    /// The "darkGray" asset catalog color resource.
    static let darkGray = DeveloperToolsSupport.ColorResource(name: "darkGray", bundle: resourceBundle)

    /// The "gray" asset catalog color resource.
    static let gray = DeveloperToolsSupport.ColorResource(name: "gray", bundle: resourceBundle)

    /// The "green" asset catalog color resource.
    static let green = DeveloperToolsSupport.ColorResource(name: "green", bundle: resourceBundle)

    /// The "indigo" asset catalog color resource.
    static let indigo = DeveloperToolsSupport.ColorResource(name: "indigo", bundle: resourceBundle)

    /// The "label" asset catalog color resource.
    static let label = DeveloperToolsSupport.ColorResource(name: "label", bundle: resourceBundle)

    /// The "lightGray" asset catalog color resource.
    static let lightGray = DeveloperToolsSupport.ColorResource(name: "lightGray", bundle: resourceBundle)

    /// The "link" asset catalog color resource.
    static let link = DeveloperToolsSupport.ColorResource(name: "link", bundle: resourceBundle)

    /// The "magenta" asset catalog color resource.
    static let magenta = DeveloperToolsSupport.ColorResource(name: "magenta", bundle: resourceBundle)

    /// The "mint" asset catalog color resource.
    static let mint = DeveloperToolsSupport.ColorResource(name: "mint", bundle: resourceBundle)

    /// The "opaqueSeparator" asset catalog color resource.
    static let opaqueSeparator = DeveloperToolsSupport.ColorResource(name: "opaqueSeparator", bundle: resourceBundle)

    /// The "orange" asset catalog color resource.
    static let orange = DeveloperToolsSupport.ColorResource(name: "orange", bundle: resourceBundle)

    /// The "pink" asset catalog color resource.
    static let pink = DeveloperToolsSupport.ColorResource(name: "pink", bundle: resourceBundle)

    /// The "placeholderText" asset catalog color resource.
    static let placeholderText = DeveloperToolsSupport.ColorResource(name: "placeholderText", bundle: resourceBundle)

    /// The "primary" asset catalog color resource.
    static let primary = DeveloperToolsSupport.ColorResource(name: "primary", bundle: resourceBundle)

    /// The "purple" asset catalog color resource.
    static let purple = DeveloperToolsSupport.ColorResource(name: "purple", bundle: resourceBundle)

    /// The "quaternaryLabel" asset catalog color resource.
    static let quaternaryLabel = DeveloperToolsSupport.ColorResource(name: "quaternaryLabel", bundle: resourceBundle)

    /// The "red" asset catalog color resource.
    static let red = DeveloperToolsSupport.ColorResource(name: "red", bundle: resourceBundle)

    /// The "secondary" asset catalog color resource.
    static let secondary = DeveloperToolsSupport.ColorResource(name: "secondary", bundle: resourceBundle)

    /// The "secondaryLabel" asset catalog color resource.
    static let secondaryLabel = DeveloperToolsSupport.ColorResource(name: "secondaryLabel", bundle: resourceBundle)

    /// The "selectedTextColor" asset catalog color resource.
    static let selectedText = DeveloperToolsSupport.ColorResource(name: "selectedTextColor", bundle: resourceBundle)

    /// The "separator" asset catalog color resource.
    static let separator = DeveloperToolsSupport.ColorResource(name: "separator", bundle: resourceBundle)

    /// The "systemBackground" asset catalog color resource.
    static let systemBackground = DeveloperToolsSupport.ColorResource(name: "systemBackground", bundle: resourceBundle)

    /// The "systemBlue" asset catalog color resource.
    static let systemBlue = DeveloperToolsSupport.ColorResource(name: "systemBlue", bundle: resourceBundle)

    /// The "teal" asset catalog color resource.
    static let teal = DeveloperToolsSupport.ColorResource(name: "teal", bundle: resourceBundle)

    /// The "tertiaryLabel" asset catalog color resource.
    static let tertiaryLabel = DeveloperToolsSupport.ColorResource(name: "tertiaryLabel", bundle: resourceBundle)

    /// The "textColor" asset catalog color resource.
    static let text = DeveloperToolsSupport.ColorResource(name: "textColor", bundle: resourceBundle)

    /// The "tintColor" asset catalog color resource.
    static let tint = DeveloperToolsSupport.ColorResource(name: "tintColor", bundle: resourceBundle)

    /// The "white" asset catalog color resource.
    static let white = DeveloperToolsSupport.ColorResource(name: "white", bundle: resourceBundle)

    /// The "windowBackgroundColor" asset catalog color resource.
    static let windowBackground = DeveloperToolsSupport.ColorResource(name: "windowBackgroundColor", bundle: resourceBundle)

    /// The "yellow" asset catalog color resource.
    static let yellow = DeveloperToolsSupport.ColorResource(name: "yellow", bundle: resourceBundle)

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

    /// The "accentColor" asset catalog color.
    static var accent: AppKit.NSColor {
#if !targetEnvironment(macCatalyst)
        .init(resource: .accent)
#else
        .init()
#endif
    }

    #warning("The \"black\" color asset name resolves to a conflicting NSColor symbol \"black\". Try renaming the asset.")

    #warning("The \"blue\" color asset name resolves to a conflicting NSColor symbol \"blue\". Try renaming the asset.")

    #warning("The \"brown\" color asset name resolves to a conflicting NSColor symbol \"brown\". Try renaming the asset.")

    #warning("The \"clear\" color asset name resolves to a conflicting NSColor symbol \"clear\". Try renaming the asset.")

    /// The "controlColor" asset catalog color.
    static var control: AppKit.NSColor {
#if !targetEnvironment(macCatalyst)
        .init(resource: .control)
#else
        .init()
#endif
    }

    #warning("The \"cyan\" color asset name resolves to a conflicting NSColor symbol \"cyan\". Try renaming the asset.")

    #warning("The \"darkGray\" color asset name resolves to a conflicting NSColor symbol \"darkGray\". Try renaming the asset.")

    #warning("The \"gray\" color asset name resolves to a conflicting NSColor symbol \"gray\". Try renaming the asset.")

    #warning("The \"green\" color asset name resolves to a conflicting NSColor symbol \"green\". Try renaming the asset.")

    /// The "indigo" asset catalog color.
    static var indigo: AppKit.NSColor {
#if !targetEnvironment(macCatalyst)
        .init(resource: .indigo)
#else
        .init()
#endif
    }

    /// The "label" asset catalog color.
    static var label: AppKit.NSColor {
#if !targetEnvironment(macCatalyst)
        .init(resource: .label)
#else
        .init()
#endif
    }

    #warning("The \"lightGray\" color asset name resolves to a conflicting NSColor symbol \"lightGray\". Try renaming the asset.")

    /// The "link" asset catalog color.
    static var link: AppKit.NSColor {
#if !targetEnvironment(macCatalyst)
        .init(resource: .link)
#else
        .init()
#endif
    }

    #warning("The \"magenta\" color asset name resolves to a conflicting NSColor symbol \"magenta\". Try renaming the asset.")

    /// The "mint" asset catalog color.
    static var mint: AppKit.NSColor {
#if !targetEnvironment(macCatalyst)
        .init(resource: .mint)
#else
        .init()
#endif
    }

    /// The "opaqueSeparator" asset catalog color.
    static var opaqueSeparator: AppKit.NSColor {
#if !targetEnvironment(macCatalyst)
        .init(resource: .opaqueSeparator)
#else
        .init()
#endif
    }

    #warning("The \"orange\" color asset name resolves to a conflicting NSColor symbol \"orange\". Try renaming the asset.")

    /// The "pink" asset catalog color.
    static var pink: AppKit.NSColor {
#if !targetEnvironment(macCatalyst)
        .init(resource: .pink)
#else
        .init()
#endif
    }

    /// The "placeholderText" asset catalog color.
    static var placeholderText: AppKit.NSColor {
#if !targetEnvironment(macCatalyst)
        .init(resource: .placeholderText)
#else
        .init()
#endif
    }

    /// The "primary" asset catalog color.
    static var primary: AppKit.NSColor {
#if !targetEnvironment(macCatalyst)
        .init(resource: .primary)
#else
        .init()
#endif
    }

    #warning("The \"purple\" color asset name resolves to a conflicting NSColor symbol \"purple\". Try renaming the asset.")

    /// The "quaternaryLabel" asset catalog color.
    static var quaternaryLabel: AppKit.NSColor {
#if !targetEnvironment(macCatalyst)
        .init(resource: .quaternaryLabel)
#else
        .init()
#endif
    }

    #warning("The \"red\" color asset name resolves to a conflicting NSColor symbol \"red\". Try renaming the asset.")

    /// The "secondary" asset catalog color.
    static var secondary: AppKit.NSColor {
#if !targetEnvironment(macCatalyst)
        .init(resource: .secondary)
#else
        .init()
#endif
    }

    /// The "secondaryLabel" asset catalog color.
    static var secondaryLabel: AppKit.NSColor {
#if !targetEnvironment(macCatalyst)
        .init(resource: .secondaryLabel)
#else
        .init()
#endif
    }

    /// The "selectedTextColor" asset catalog color.
    static var selectedText: AppKit.NSColor {
#if !targetEnvironment(macCatalyst)
        .init(resource: .selectedText)
#else
        .init()
#endif
    }

    /// The "separator" asset catalog color.
    static var separator: AppKit.NSColor {
#if !targetEnvironment(macCatalyst)
        .init(resource: .separator)
#else
        .init()
#endif
    }

    /// The "systemBackground" asset catalog color.
    static var systemBackground: AppKit.NSColor {
#if !targetEnvironment(macCatalyst)
        .init(resource: .systemBackground)
#else
        .init()
#endif
    }

    #warning("The \"systemBlue\" color asset name resolves to a conflicting NSColor symbol \"systemBlue\". Try renaming the asset.")

    /// The "teal" asset catalog color.
    static var teal: AppKit.NSColor {
#if !targetEnvironment(macCatalyst)
        .init(resource: .teal)
#else
        .init()
#endif
    }

    /// The "tertiaryLabel" asset catalog color.
    static var tertiaryLabel: AppKit.NSColor {
#if !targetEnvironment(macCatalyst)
        .init(resource: .tertiaryLabel)
#else
        .init()
#endif
    }

    /// The "textColor" asset catalog color.
    static var text: AppKit.NSColor {
#if !targetEnvironment(macCatalyst)
        .init(resource: .text)
#else
        .init()
#endif
    }

    /// The "tintColor" asset catalog color.
    static var tint: AppKit.NSColor {
#if !targetEnvironment(macCatalyst)
        .init(resource: .tint)
#else
        .init()
#endif
    }

    #warning("The \"white\" color asset name resolves to a conflicting NSColor symbol \"white\". Try renaming the asset.")

    /// The "windowBackgroundColor" asset catalog color.
    static var windowBackground: AppKit.NSColor {
#if !targetEnvironment(macCatalyst)
        .init(resource: .windowBackground)
#else
        .init()
#endif
    }

    #warning("The \"yellow\" color asset name resolves to a conflicting NSColor symbol \"yellow\". Try renaming the asset.")

}
#endif

#if canImport(UIKit)
@available(iOS 17.0, tvOS 17.0, *)
@available(watchOS, unavailable)
extension UIKit.UIColor {

    /// The "accentColor" asset catalog color.
    static var accent: UIKit.UIColor {
#if !os(watchOS)
        .init(resource: .accent)
#else
        .init()
#endif
    }

    #warning("The \"black\" color asset name resolves to a conflicting UIColor symbol \"black\". Try renaming the asset.")

    #warning("The \"blue\" color asset name resolves to a conflicting UIColor symbol \"blue\". Try renaming the asset.")

    #warning("The \"brown\" color asset name resolves to a conflicting UIColor symbol \"brown\". Try renaming the asset.")

    #warning("The \"clear\" color asset name resolves to a conflicting UIColor symbol \"clear\". Try renaming the asset.")

    /// The "controlColor" asset catalog color.
    static var control: UIKit.UIColor {
#if !os(watchOS)
        .init(resource: .control)
#else
        .init()
#endif
    }

    #warning("The \"cyan\" color asset name resolves to a conflicting UIColor symbol \"cyan\". Try renaming the asset.")

    #warning("The \"darkGray\" color asset name resolves to a conflicting UIColor symbol \"darkGray\". Try renaming the asset.")

    #warning("The \"gray\" color asset name resolves to a conflicting UIColor symbol \"gray\". Try renaming the asset.")

    #warning("The \"green\" color asset name resolves to a conflicting UIColor symbol \"green\". Try renaming the asset.")

    /// The "indigo" asset catalog color.
    static var indigo: UIKit.UIColor {
#if !os(watchOS)
        .init(resource: .indigo)
#else
        .init()
#endif
    }

    #warning("The \"label\" color asset name resolves to a conflicting UIColor symbol \"label\". Try renaming the asset.")

    #warning("The \"lightGray\" color asset name resolves to a conflicting UIColor symbol \"lightGray\". Try renaming the asset.")

    #warning("The \"link\" color asset name resolves to a conflicting UIColor symbol \"link\". Try renaming the asset.")

    #warning("The \"magenta\" color asset name resolves to a conflicting UIColor symbol \"magenta\". Try renaming the asset.")

    /// The "mint" asset catalog color.
    static var mint: UIKit.UIColor {
#if !os(watchOS)
        .init(resource: .mint)
#else
        .init()
#endif
    }

    #warning("The \"opaqueSeparator\" color asset name resolves to a conflicting UIColor symbol \"opaqueSeparator\". Try renaming the asset.")

    #warning("The \"orange\" color asset name resolves to a conflicting UIColor symbol \"orange\". Try renaming the asset.")

    /// The "pink" asset catalog color.
    static var pink: UIKit.UIColor {
#if !os(watchOS)
        .init(resource: .pink)
#else
        .init()
#endif
    }

    #warning("The \"placeholderText\" color asset name resolves to a conflicting UIColor symbol \"placeholderText\". Try renaming the asset.")

    /// The "primary" asset catalog color.
    static var primary: UIKit.UIColor {
#if !os(watchOS)
        .init(resource: .primary)
#else
        .init()
#endif
    }

    #warning("The \"purple\" color asset name resolves to a conflicting UIColor symbol \"purple\". Try renaming the asset.")

    #warning("The \"quaternaryLabel\" color asset name resolves to a conflicting UIColor symbol \"quaternaryLabel\". Try renaming the asset.")

    #warning("The \"red\" color asset name resolves to a conflicting UIColor symbol \"red\". Try renaming the asset.")

    /// The "secondary" asset catalog color.
    static var secondary: UIKit.UIColor {
#if !os(watchOS)
        .init(resource: .secondary)
#else
        .init()
#endif
    }

    #warning("The \"secondaryLabel\" color asset name resolves to a conflicting UIColor symbol \"secondaryLabel\". Try renaming the asset.")

    /// The "selectedTextColor" asset catalog color.
    static var selectedText: UIKit.UIColor {
#if !os(watchOS)
        .init(resource: .selectedText)
#else
        .init()
#endif
    }

    #warning("The \"separator\" color asset name resolves to a conflicting UIColor symbol \"separator\". Try renaming the asset.")

    #warning("The \"systemBackground\" color asset name resolves to a conflicting UIColor symbol \"systemBackground\". Try renaming the asset.")

    #warning("The \"systemBlue\" color asset name resolves to a conflicting UIColor symbol \"systemBlue\". Try renaming the asset.")

    /// The "teal" asset catalog color.
    static var teal: UIKit.UIColor {
#if !os(watchOS)
        .init(resource: .teal)
#else
        .init()
#endif
    }

    #warning("The \"tertiaryLabel\" color asset name resolves to a conflicting UIColor symbol \"tertiaryLabel\". Try renaming the asset.")

    /// The "textColor" asset catalog color.
    static var text: UIKit.UIColor {
#if !os(watchOS)
        .init(resource: .text)
#else
        .init()
#endif
    }

    /// The "tintColor" asset catalog color.
    static var tint: UIKit.UIColor {
#if !os(watchOS)
        .init(resource: .tint)
#else
        .init()
#endif
    }

    #warning("The \"white\" color asset name resolves to a conflicting UIColor symbol \"white\". Try renaming the asset.")

    /// The "windowBackgroundColor" asset catalog color.
    static var windowBackground: UIKit.UIColor {
#if !os(watchOS)
        .init(resource: .windowBackground)
#else
        .init()
#endif
    }

    #warning("The \"yellow\" color asset name resolves to a conflicting UIColor symbol \"yellow\". Try renaming the asset.")

}
#endif

#if canImport(SwiftUI)
@available(iOS 17.0, macOS 14.0, tvOS 17.0, watchOS 10.0, *)
extension SwiftUI.Color {

    /// The "accentColor" asset catalog color.
    static var accent: SwiftUI.Color { .init(.accent) }

    #warning("The \"black\" color asset name resolves to a conflicting Color symbol \"black\". Try renaming the asset.")

    #warning("The \"blue\" color asset name resolves to a conflicting Color symbol \"blue\". Try renaming the asset.")

    #warning("The \"brown\" color asset name resolves to a conflicting Color symbol \"brown\". Try renaming the asset.")

    #warning("The \"clear\" color asset name resolves to a conflicting Color symbol \"clear\". Try renaming the asset.")

    /// The "controlColor" asset catalog color.
    static var control: SwiftUI.Color { .init(.control) }

    #warning("The \"cyan\" color asset name resolves to a conflicting Color symbol \"cyan\". Try renaming the asset.")

    /// The "darkGray" asset catalog color.
    static var darkGray: SwiftUI.Color { .init(.darkGray) }

    #warning("The \"gray\" color asset name resolves to a conflicting Color symbol \"gray\". Try renaming the asset.")

    #warning("The \"green\" color asset name resolves to a conflicting Color symbol \"green\". Try renaming the asset.")

    #warning("The \"indigo\" color asset name resolves to a conflicting Color symbol \"indigo\". Try renaming the asset.")

    /// The "label" asset catalog color.
    static var label: SwiftUI.Color { .init(.label) }

    /// The "lightGray" asset catalog color.
    static var lightGray: SwiftUI.Color { .init(.lightGray) }

    /// The "link" asset catalog color.
    static var link: SwiftUI.Color { .init(.link) }

    /// The "magenta" asset catalog color.
    static var magenta: SwiftUI.Color { .init(.magenta) }

    #warning("The \"mint\" color asset name resolves to a conflicting Color symbol \"mint\". Try renaming the asset.")

    /// The "opaqueSeparator" asset catalog color.
    static var opaqueSeparator: SwiftUI.Color { .init(.opaqueSeparator) }

    #warning("The \"orange\" color asset name resolves to a conflicting Color symbol \"orange\". Try renaming the asset.")

    #warning("The \"pink\" color asset name resolves to a conflicting Color symbol \"pink\". Try renaming the asset.")

    /// The "placeholderText" asset catalog color.
    static var placeholderText: SwiftUI.Color { .init(.placeholderText) }

    #warning("The \"primary\" color asset name resolves to a conflicting Color symbol \"primary\". Try renaming the asset.")

    #warning("The \"purple\" color asset name resolves to a conflicting Color symbol \"purple\". Try renaming the asset.")

    /// The "quaternaryLabel" asset catalog color.
    static var quaternaryLabel: SwiftUI.Color { .init(.quaternaryLabel) }

    #warning("The \"red\" color asset name resolves to a conflicting Color symbol \"red\". Try renaming the asset.")

    #warning("The \"secondary\" color asset name resolves to a conflicting Color symbol \"secondary\". Try renaming the asset.")

    /// The "secondaryLabel" asset catalog color.
    static var secondaryLabel: SwiftUI.Color { .init(.secondaryLabel) }

    /// The "selectedTextColor" asset catalog color.
    static var selectedText: SwiftUI.Color { .init(.selectedText) }

    /// The "separator" asset catalog color.
    static var separator: SwiftUI.Color { .init(.separator) }

    /// The "systemBackground" asset catalog color.
    static var systemBackground: SwiftUI.Color { .init(.systemBackground) }

    /// The "systemBlue" asset catalog color.
    static var systemBlue: SwiftUI.Color { .init(.systemBlue) }

    #warning("The \"teal\" color asset name resolves to a conflicting Color symbol \"teal\". Try renaming the asset.")

    /// The "tertiaryLabel" asset catalog color.
    static var tertiaryLabel: SwiftUI.Color { .init(.tertiaryLabel) }

    /// The "textColor" asset catalog color.
    static var text: SwiftUI.Color { .init(.text) }

    /// The "tintColor" asset catalog color.
    static var tint: SwiftUI.Color { .init(.tint) }

    #warning("The \"white\" color asset name resolves to a conflicting Color symbol \"white\". Try renaming the asset.")

    /// The "windowBackgroundColor" asset catalog color.
    static var windowBackground: SwiftUI.Color { .init(.windowBackground) }

    #warning("The \"yellow\" color asset name resolves to a conflicting Color symbol \"yellow\". Try renaming the asset.")

}

@available(iOS 17.0, macOS 14.0, tvOS 17.0, watchOS 10.0, *)
extension SwiftUI.ShapeStyle where Self == SwiftUI.Color {

    /// The "accentColor" asset catalog color.
    static var accent: SwiftUI.Color { .init(.accent) }

    /// The "controlColor" asset catalog color.
    static var control: SwiftUI.Color { .init(.control) }

    /// The "darkGray" asset catalog color.
    static var darkGray: SwiftUI.Color { .init(.darkGray) }

    /// The "label" asset catalog color.
    static var label: SwiftUI.Color { .init(.label) }

    /// The "lightGray" asset catalog color.
    static var lightGray: SwiftUI.Color { .init(.lightGray) }

    /// The "link" asset catalog color.
    static var link: SwiftUI.Color { .init(.link) }

    /// The "magenta" asset catalog color.
    static var magenta: SwiftUI.Color { .init(.magenta) }

    /// The "opaqueSeparator" asset catalog color.
    static var opaqueSeparator: SwiftUI.Color { .init(.opaqueSeparator) }

    /// The "placeholderText" asset catalog color.
    static var placeholderText: SwiftUI.Color { .init(.placeholderText) }

    /// The "quaternaryLabel" asset catalog color.
    static var quaternaryLabel: SwiftUI.Color { .init(.quaternaryLabel) }

    /// The "secondaryLabel" asset catalog color.
    static var secondaryLabel: SwiftUI.Color { .init(.secondaryLabel) }

    /// The "selectedTextColor" asset catalog color.
    static var selectedText: SwiftUI.Color { .init(.selectedText) }

    /// The "separator" asset catalog color.
    static var separator: SwiftUI.Color { .init(.separator) }

    /// The "systemBackground" asset catalog color.
    static var systemBackground: SwiftUI.Color { .init(.systemBackground) }

    /// The "systemBlue" asset catalog color.
    static var systemBlue: SwiftUI.Color { .init(.systemBlue) }

    /// The "tertiaryLabel" asset catalog color.
    static var tertiaryLabel: SwiftUI.Color { .init(.tertiaryLabel) }

    /// The "textColor" asset catalog color.
    static var text: SwiftUI.Color { .init(.text) }

    /// The "tintColor" asset catalog color.
    static var tint: SwiftUI.Color { .init(.tint) }

    /// The "windowBackgroundColor" asset catalog color.
    static var windowBackground: SwiftUI.Color { .init(.windowBackground) }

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

