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

