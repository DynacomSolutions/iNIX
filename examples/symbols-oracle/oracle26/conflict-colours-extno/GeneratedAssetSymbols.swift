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

