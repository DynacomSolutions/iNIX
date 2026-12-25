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

    /// The "1st colour" asset catalog color resource.
    static let _1StColour = DeveloperToolsSupport.ColorResource(name: "1st colour", bundle: resourceBundle)

    /// The "AccentColor" asset catalog color resource.
    static let accent = DeveloperToolsSupport.ColorResource(name: "AccentColor", bundle: resourceBundle)

    /// The "Brand" asset catalog color resource.
    static let brand = DeveloperToolsSupport.ColorResource(name: "Brand", bundle: resourceBundle)

    /// The "Label Color" asset catalog color resource.
    static let label = DeveloperToolsSupport.ColorResource(name: "Label Color", bundle: resourceBundle)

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

