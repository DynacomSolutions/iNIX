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

    /// The "same" asset catalog color resource.
    static let same = DeveloperToolsSupport.ColorResource(name: "same", bundle: resourceBundle)

    /// The "dupns" asset catalog resource namespace.
    enum Dupns {

        /// The "dupns/same" asset catalog color resource.
        static let same = DeveloperToolsSupport.ColorResource(name: "dupns/same", bundle: resourceBundle)

    }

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

