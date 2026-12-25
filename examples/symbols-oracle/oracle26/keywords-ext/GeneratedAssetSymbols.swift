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

    /// The "Any" asset catalog image resource.
    static let any = DeveloperToolsSupport.ImageResource(name: "Any", bundle: resourceBundle)

    /// The "Protocol" asset catalog image resource.
    static let `protocol` = DeveloperToolsSupport.ImageResource(name: "Protocol", bundle: resourceBundle)

    /// The "Self" asset catalog image resource.
    static let `self` = DeveloperToolsSupport.ImageResource(name: "Self", bundle: resourceBundle)

    /// The "Type" asset catalog image resource.
    static let type = DeveloperToolsSupport.ImageResource(name: "Type", bundle: resourceBundle)

    /// The "actor" asset catalog image resource.
    static let actor = DeveloperToolsSupport.ImageResource(name: "actor", bundle: resourceBundle)

    /// The "as" asset catalog image resource.
    static let `as` = DeveloperToolsSupport.ImageResource(name: "as", bundle: resourceBundle)

    /// The "associatedtype" asset catalog image resource.
    static let `associatedtype` = DeveloperToolsSupport.ImageResource(name: "associatedtype", bundle: resourceBundle)

    /// The "async" asset catalog image resource.
    static let async = DeveloperToolsSupport.ImageResource(name: "async", bundle: resourceBundle)

    /// The "await" asset catalog image resource.
    static let await = DeveloperToolsSupport.ImageResource(name: "await", bundle: resourceBundle)

    /// The "borrowing" asset catalog image resource.
    static let borrowing = DeveloperToolsSupport.ImageResource(name: "borrowing", bundle: resourceBundle)

    /// The "break" asset catalog image resource.
    static let `break` = DeveloperToolsSupport.ImageResource(name: "break", bundle: resourceBundle)

    /// The "case" asset catalog image resource.
    static let `case` = DeveloperToolsSupport.ImageResource(name: "case", bundle: resourceBundle)

    /// The "catch" asset catalog image resource.
    static let `catch` = DeveloperToolsSupport.ImageResource(name: "catch", bundle: resourceBundle)

    /// The "class" asset catalog image resource.
    static let `class` = DeveloperToolsSupport.ImageResource(name: "class", bundle: resourceBundle)

    /// The "consume" asset catalog image resource.
    static let consume = DeveloperToolsSupport.ImageResource(name: "consume", bundle: resourceBundle)

    /// The "consuming" asset catalog image resource.
    static let consuming = DeveloperToolsSupport.ImageResource(name: "consuming", bundle: resourceBundle)

    /// The "continue" asset catalog image resource.
    static let `continue` = DeveloperToolsSupport.ImageResource(name: "continue", bundle: resourceBundle)

    /// The "convenience" asset catalog image resource.
    static let convenience = DeveloperToolsSupport.ImageResource(name: "convenience", bundle: resourceBundle)

    /// The "copy" asset catalog image resource.
    static let copy = DeveloperToolsSupport.ImageResource(name: "copy", bundle: resourceBundle)

    /// The "default" asset catalog image resource.
    static let `default` = DeveloperToolsSupport.ImageResource(name: "default", bundle: resourceBundle)

    /// The "defer" asset catalog image resource.
    static let `defer` = DeveloperToolsSupport.ImageResource(name: "defer", bundle: resourceBundle)

    /// The "deinit" asset catalog image resource.
    static let `deinit` = DeveloperToolsSupport.ImageResource(name: "deinit", bundle: resourceBundle)

    /// The "didSet" asset catalog image resource.
    static let didSet = DeveloperToolsSupport.ImageResource(name: "didSet", bundle: resourceBundle)

    /// The "discard" asset catalog image resource.
    static let discard = DeveloperToolsSupport.ImageResource(name: "discard", bundle: resourceBundle)

    /// The "do" asset catalog image resource.
    static let `do` = DeveloperToolsSupport.ImageResource(name: "do", bundle: resourceBundle)

    /// The "dynamic" asset catalog image resource.
    static let dynamic = DeveloperToolsSupport.ImageResource(name: "dynamic", bundle: resourceBundle)

    /// The "each" asset catalog image resource.
    static let each = DeveloperToolsSupport.ImageResource(name: "each", bundle: resourceBundle)

    /// The "else" asset catalog image resource.
    static let `else` = DeveloperToolsSupport.ImageResource(name: "else", bundle: resourceBundle)

    /// The "enum" asset catalog image resource.
    static let `enum` = DeveloperToolsSupport.ImageResource(name: "enum", bundle: resourceBundle)

    /// The "extension" asset catalog image resource.
    static let `extension` = DeveloperToolsSupport.ImageResource(name: "extension", bundle: resourceBundle)

    /// The "fallthrough" asset catalog image resource.
    static let `fallthrough` = DeveloperToolsSupport.ImageResource(name: "fallthrough", bundle: resourceBundle)

    /// The "false" asset catalog image resource.
    static let `false` = DeveloperToolsSupport.ImageResource(name: "false", bundle: resourceBundle)

    /// The "fileprivate" asset catalog image resource.
    static let `fileprivate` = DeveloperToolsSupport.ImageResource(name: "fileprivate", bundle: resourceBundle)

    /// The "final" asset catalog image resource.
    static let final = DeveloperToolsSupport.ImageResource(name: "final", bundle: resourceBundle)

    /// The "for" asset catalog image resource.
    static let `for` = DeveloperToolsSupport.ImageResource(name: "for", bundle: resourceBundle)

    /// The "func" asset catalog image resource.
    static let `func` = DeveloperToolsSupport.ImageResource(name: "func", bundle: resourceBundle)

    /// The "get" asset catalog image resource.
    static let get = DeveloperToolsSupport.ImageResource(name: "get", bundle: resourceBundle)

    /// The "guard" asset catalog image resource.
    static let `guard` = DeveloperToolsSupport.ImageResource(name: "guard", bundle: resourceBundle)

    /// The "if" asset catalog image resource.
    static let `if` = DeveloperToolsSupport.ImageResource(name: "if", bundle: resourceBundle)

    /// The "import" asset catalog image resource.
    static let `import` = DeveloperToolsSupport.ImageResource(name: "import", bundle: resourceBundle)

    /// The "in" asset catalog image resource.
    static let `in` = DeveloperToolsSupport.ImageResource(name: "in", bundle: resourceBundle)

    /// The "indirect" asset catalog image resource.
    static let indirect = DeveloperToolsSupport.ImageResource(name: "indirect", bundle: resourceBundle)

    /// The "init" asset catalog image resource.
    static let `init` = DeveloperToolsSupport.ImageResource(name: "init", bundle: resourceBundle)

    /// The "init2" asset catalog image resource.
    static let init2 = DeveloperToolsSupport.ImageResource(name: "init2", bundle: resourceBundle)

    /// The "inout" asset catalog image resource.
    static let `inout` = DeveloperToolsSupport.ImageResource(name: "inout", bundle: resourceBundle)

    /// The "internal" asset catalog image resource.
    static let `internal` = DeveloperToolsSupport.ImageResource(name: "internal", bundle: resourceBundle)

    /// The "is" asset catalog image resource.
    static let `is` = DeveloperToolsSupport.ImageResource(name: "is", bundle: resourceBundle)

    /// The "lazy" asset catalog image resource.
    static let lazy = DeveloperToolsSupport.ImageResource(name: "lazy", bundle: resourceBundle)

    /// The "let" asset catalog image resource.
    static let `let` = DeveloperToolsSupport.ImageResource(name: "let", bundle: resourceBundle)

    /// The "macro" asset catalog image resource.
    static let macro = DeveloperToolsSupport.ImageResource(name: "macro", bundle: resourceBundle)

    /// The "mutating" asset catalog image resource.
    static let mutating = DeveloperToolsSupport.ImageResource(name: "mutating", bundle: resourceBundle)

    /// The "nil" asset catalog image resource.
    static let `nil` = DeveloperToolsSupport.ImageResource(name: "nil", bundle: resourceBundle)

    /// The "nonmutating" asset catalog image resource.
    static let nonmutating = DeveloperToolsSupport.ImageResource(name: "nonmutating", bundle: resourceBundle)

    /// The "open" asset catalog image resource.
    static let open = DeveloperToolsSupport.ImageResource(name: "open", bundle: resourceBundle)

    /// The "operator" asset catalog image resource.
    static let `operator` = DeveloperToolsSupport.ImageResource(name: "operator", bundle: resourceBundle)

    /// The "optional" asset catalog image resource.
    static let optional = DeveloperToolsSupport.ImageResource(name: "optional", bundle: resourceBundle)

    /// The "override" asset catalog image resource.
    static let override = DeveloperToolsSupport.ImageResource(name: "override", bundle: resourceBundle)

    /// The "package" asset catalog image resource.
    static let package = DeveloperToolsSupport.ImageResource(name: "package", bundle: resourceBundle)

    /// The "precedencegroup" asset catalog image resource.
    static let `precedencegroup` = DeveloperToolsSupport.ImageResource(name: "precedencegroup", bundle: resourceBundle)

    /// The "private" asset catalog image resource.
    static let `private` = DeveloperToolsSupport.ImageResource(name: "private", bundle: resourceBundle)

    /// The "public" asset catalog image resource.
    static let `public` = DeveloperToolsSupport.ImageResource(name: "public", bundle: resourceBundle)

    /// The "repeat" asset catalog image resource.
    static let `repeat` = DeveloperToolsSupport.ImageResource(name: "repeat", bundle: resourceBundle)

    /// The "required" asset catalog image resource.
    static let required = DeveloperToolsSupport.ImageResource(name: "required", bundle: resourceBundle)

    /// The "rethrows" asset catalog image resource.
    static let `rethrows` = DeveloperToolsSupport.ImageResource(name: "rethrows", bundle: resourceBundle)

    /// The "return" asset catalog image resource.
    static let `return` = DeveloperToolsSupport.ImageResource(name: "return", bundle: resourceBundle)

    /// The "set" asset catalog image resource.
    static let set = DeveloperToolsSupport.ImageResource(name: "set", bundle: resourceBundle)

    /// The "some" asset catalog image resource.
    static let some = DeveloperToolsSupport.ImageResource(name: "some", bundle: resourceBundle)

    /// The "static" asset catalog image resource.
    static let `static` = DeveloperToolsSupport.ImageResource(name: "static", bundle: resourceBundle)

    /// The "struct" asset catalog image resource.
    static let `struct` = DeveloperToolsSupport.ImageResource(name: "struct", bundle: resourceBundle)

    /// The "subscript" asset catalog image resource.
    static let `subscript` = DeveloperToolsSupport.ImageResource(name: "subscript", bundle: resourceBundle)

    /// The "super" asset catalog image resource.
    static let `super` = DeveloperToolsSupport.ImageResource(name: "super", bundle: resourceBundle)

    /// The "switch" asset catalog image resource.
    static let `switch` = DeveloperToolsSupport.ImageResource(name: "switch", bundle: resourceBundle)

    /// The "throw" asset catalog image resource.
    static let `throw` = DeveloperToolsSupport.ImageResource(name: "throw", bundle: resourceBundle)

    /// The "throws" asset catalog image resource.
    static let `throws` = DeveloperToolsSupport.ImageResource(name: "throws", bundle: resourceBundle)

    /// The "true" asset catalog image resource.
    static let `true` = DeveloperToolsSupport.ImageResource(name: "true", bundle: resourceBundle)

    /// The "try" asset catalog image resource.
    static let `try` = DeveloperToolsSupport.ImageResource(name: "try", bundle: resourceBundle)

    /// The "typealias" asset catalog image resource.
    static let `typealias` = DeveloperToolsSupport.ImageResource(name: "typealias", bundle: resourceBundle)

    /// The "unowned" asset catalog image resource.
    static let unowned = DeveloperToolsSupport.ImageResource(name: "unowned", bundle: resourceBundle)

    /// The "var" asset catalog image resource.
    static let `var` = DeveloperToolsSupport.ImageResource(name: "var", bundle: resourceBundle)

    /// The "weak" asset catalog image resource.
    static let weak = DeveloperToolsSupport.ImageResource(name: "weak", bundle: resourceBundle)

    /// The "where" asset catalog image resource.
    static let `where` = DeveloperToolsSupport.ImageResource(name: "where", bundle: resourceBundle)

    /// The "while" asset catalog image resource.
    static let `while` = DeveloperToolsSupport.ImageResource(name: "while", bundle: resourceBundle)

    /// The "willSet" asset catalog image resource.
    static let willSet = DeveloperToolsSupport.ImageResource(name: "willSet", bundle: resourceBundle)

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

    /// The "Any" asset catalog image.
    static var any: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .any)
#else
        .init()
#endif
    }

    /// The "Protocol" asset catalog image.
    static var `protocol`: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .`protocol`)
#else
        .init()
#endif
    }

    /// The "Self" asset catalog image.
    static var `self`: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .`self`)
#else
        .init()
#endif
    }

    /// The "Type" asset catalog image.
    static var type: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .type)
#else
        .init()
#endif
    }

    /// The "actor" asset catalog image.
    static var actor: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .actor)
#else
        .init()
#endif
    }

    /// The "as" asset catalog image.
    static var `as`: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .`as`)
#else
        .init()
#endif
    }

    /// The "associatedtype" asset catalog image.
    static var `associatedtype`: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .`associatedtype`)
#else
        .init()
#endif
    }

    /// The "async" asset catalog image.
    static var async: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .async)
#else
        .init()
#endif
    }

    /// The "await" asset catalog image.
    static var await: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .await)
#else
        .init()
#endif
    }

    /// The "borrowing" asset catalog image.
    static var borrowing: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .borrowing)
#else
        .init()
#endif
    }

    /// The "break" asset catalog image.
    static var `break`: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .`break`)
#else
        .init()
#endif
    }

    /// The "case" asset catalog image.
    static var `case`: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .`case`)
#else
        .init()
#endif
    }

    /// The "catch" asset catalog image.
    static var `catch`: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .`catch`)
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

    /// The "consume" asset catalog image.
    static var consume: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .consume)
#else
        .init()
#endif
    }

    /// The "consuming" asset catalog image.
    static var consuming: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .consuming)
#else
        .init()
#endif
    }

    /// The "continue" asset catalog image.
    static var `continue`: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .`continue`)
#else
        .init()
#endif
    }

    /// The "convenience" asset catalog image.
    static var convenience: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .convenience)
#else
        .init()
#endif
    }

    /// The "copy" asset catalog image.
    static var copy: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .copy)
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

    /// The "defer" asset catalog image.
    static var `defer`: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .`defer`)
#else
        .init()
#endif
    }

    /// The "deinit" asset catalog image.
    static var `deinit`: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .`deinit`)
#else
        .init()
#endif
    }

    /// The "didSet" asset catalog image.
    static var didSet: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .didSet)
#else
        .init()
#endif
    }

    /// The "discard" asset catalog image.
    static var discard: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .discard)
#else
        .init()
#endif
    }

    /// The "do" asset catalog image.
    static var `do`: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .`do`)
#else
        .init()
#endif
    }

    /// The "dynamic" asset catalog image.
    static var dynamic: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .dynamic)
#else
        .init()
#endif
    }

    /// The "each" asset catalog image.
    static var each: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .each)
#else
        .init()
#endif
    }

    /// The "else" asset catalog image.
    static var `else`: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .`else`)
#else
        .init()
#endif
    }

    /// The "enum" asset catalog image.
    static var `enum`: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .`enum`)
#else
        .init()
#endif
    }

    /// The "extension" asset catalog image.
    static var `extension`: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .`extension`)
#else
        .init()
#endif
    }

    /// The "fallthrough" asset catalog image.
    static var `fallthrough`: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .`fallthrough`)
#else
        .init()
#endif
    }

    /// The "false" asset catalog image.
    static var `false`: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .`false`)
#else
        .init()
#endif
    }

    /// The "fileprivate" asset catalog image.
    static var `fileprivate`: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .`fileprivate`)
#else
        .init()
#endif
    }

    /// The "final" asset catalog image.
    static var final: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .final)
#else
        .init()
#endif
    }

    /// The "for" asset catalog image.
    static var `for`: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .`for`)
#else
        .init()
#endif
    }

    /// The "func" asset catalog image.
    static var `func`: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .`func`)
#else
        .init()
#endif
    }

    /// The "get" asset catalog image.
    static var get: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .get)
#else
        .init()
#endif
    }

    /// The "guard" asset catalog image.
    static var `guard`: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .`guard`)
#else
        .init()
#endif
    }

    /// The "if" asset catalog image.
    static var `if`: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .`if`)
#else
        .init()
#endif
    }

    /// The "import" asset catalog image.
    static var `import`: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .`import`)
#else
        .init()
#endif
    }

    /// The "in" asset catalog image.
    static var `in`: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .`in`)
#else
        .init()
#endif
    }

    /// The "indirect" asset catalog image.
    static var indirect: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .indirect)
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

    /// The "init2" asset catalog image.
    static var init2: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .init2)
#else
        .init()
#endif
    }

    /// The "inout" asset catalog image.
    static var `inout`: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .`inout`)
#else
        .init()
#endif
    }

    /// The "internal" asset catalog image.
    static var `internal`: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .`internal`)
#else
        .init()
#endif
    }

    /// The "is" asset catalog image.
    static var `is`: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .`is`)
#else
        .init()
#endif
    }

    /// The "lazy" asset catalog image.
    static var lazy: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .lazy)
#else
        .init()
#endif
    }

    /// The "let" asset catalog image.
    static var `let`: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .`let`)
#else
        .init()
#endif
    }

    /// The "macro" asset catalog image.
    static var macro: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .macro)
#else
        .init()
#endif
    }

    /// The "mutating" asset catalog image.
    static var mutating: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .mutating)
#else
        .init()
#endif
    }

    /// The "nil" asset catalog image.
    static var `nil`: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .`nil`)
#else
        .init()
#endif
    }

    /// The "nonmutating" asset catalog image.
    static var nonmutating: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .nonmutating)
#else
        .init()
#endif
    }

    /// The "open" asset catalog image.
    static var open: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .open)
#else
        .init()
#endif
    }

    /// The "operator" asset catalog image.
    static var `operator`: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .`operator`)
#else
        .init()
#endif
    }

    /// The "optional" asset catalog image.
    static var optional: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .optional)
#else
        .init()
#endif
    }

    /// The "override" asset catalog image.
    static var override: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .override)
#else
        .init()
#endif
    }

    /// The "package" asset catalog image.
    static var package: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .package)
#else
        .init()
#endif
    }

    /// The "precedencegroup" asset catalog image.
    static var `precedencegroup`: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .`precedencegroup`)
#else
        .init()
#endif
    }

    /// The "private" asset catalog image.
    static var `private`: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .`private`)
#else
        .init()
#endif
    }

    /// The "public" asset catalog image.
    static var `public`: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .`public`)
#else
        .init()
#endif
    }

    /// The "repeat" asset catalog image.
    static var `repeat`: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .`repeat`)
#else
        .init()
#endif
    }

    /// The "required" asset catalog image.
    static var required: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .required)
#else
        .init()
#endif
    }

    /// The "rethrows" asset catalog image.
    static var `rethrows`: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .`rethrows`)
#else
        .init()
#endif
    }

    /// The "return" asset catalog image.
    static var `return`: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .`return`)
#else
        .init()
#endif
    }

    /// The "set" asset catalog image.
    static var set: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .set)
#else
        .init()
#endif
    }

    /// The "some" asset catalog image.
    static var some: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .some)
#else
        .init()
#endif
    }

    /// The "static" asset catalog image.
    static var `static`: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .`static`)
#else
        .init()
#endif
    }

    /// The "struct" asset catalog image.
    static var `struct`: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .`struct`)
#else
        .init()
#endif
    }

    /// The "subscript" asset catalog image.
    static var `subscript`: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .`subscript`)
#else
        .init()
#endif
    }

    /// The "super" asset catalog image.
    static var `super`: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .`super`)
#else
        .init()
#endif
    }

    /// The "switch" asset catalog image.
    static var `switch`: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .`switch`)
#else
        .init()
#endif
    }

    /// The "throw" asset catalog image.
    static var `throw`: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .`throw`)
#else
        .init()
#endif
    }

    /// The "throws" asset catalog image.
    static var `throws`: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .`throws`)
#else
        .init()
#endif
    }

    /// The "true" asset catalog image.
    static var `true`: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .`true`)
#else
        .init()
#endif
    }

    /// The "try" asset catalog image.
    static var `try`: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .`try`)
#else
        .init()
#endif
    }

    /// The "typealias" asset catalog image.
    static var `typealias`: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .`typealias`)
#else
        .init()
#endif
    }

    /// The "unowned" asset catalog image.
    static var unowned: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .unowned)
#else
        .init()
#endif
    }

    /// The "var" asset catalog image.
    static var `var`: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .`var`)
#else
        .init()
#endif
    }

    /// The "weak" asset catalog image.
    static var weak: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .weak)
#else
        .init()
#endif
    }

    /// The "where" asset catalog image.
    static var `where`: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .`where`)
#else
        .init()
#endif
    }

    /// The "while" asset catalog image.
    static var `while`: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .`while`)
#else
        .init()
#endif
    }

    /// The "willSet" asset catalog image.
    static var willSet: AppKit.NSImage {
#if !targetEnvironment(macCatalyst)
        .init(resource: .willSet)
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

    /// The "Any" asset catalog image.
    static var any: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .any)
#else
        .init()
#endif
    }

    /// The "Protocol" asset catalog image.
    static var `protocol`: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .`protocol`)
#else
        .init()
#endif
    }

    /// The "Self" asset catalog image.
    static var `self`: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .`self`)
#else
        .init()
#endif
    }

    /// The "Type" asset catalog image.
    static var type: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .type)
#else
        .init()
#endif
    }

    /// The "actor" asset catalog image.
    static var actor: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .actor)
#else
        .init()
#endif
    }

    /// The "as" asset catalog image.
    static var `as`: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .`as`)
#else
        .init()
#endif
    }

    /// The "associatedtype" asset catalog image.
    static var `associatedtype`: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .`associatedtype`)
#else
        .init()
#endif
    }

    /// The "async" asset catalog image.
    static var async: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .async)
#else
        .init()
#endif
    }

    /// The "await" asset catalog image.
    static var await: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .await)
#else
        .init()
#endif
    }

    /// The "borrowing" asset catalog image.
    static var borrowing: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .borrowing)
#else
        .init()
#endif
    }

    /// The "break" asset catalog image.
    static var `break`: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .`break`)
#else
        .init()
#endif
    }

    /// The "case" asset catalog image.
    static var `case`: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .`case`)
#else
        .init()
#endif
    }

    /// The "catch" asset catalog image.
    static var `catch`: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .`catch`)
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

    /// The "consume" asset catalog image.
    static var consume: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .consume)
#else
        .init()
#endif
    }

    /// The "consuming" asset catalog image.
    static var consuming: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .consuming)
#else
        .init()
#endif
    }

    /// The "continue" asset catalog image.
    static var `continue`: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .`continue`)
#else
        .init()
#endif
    }

    /// The "convenience" asset catalog image.
    static var convenience: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .convenience)
#else
        .init()
#endif
    }

    /// The "copy" asset catalog image.
    static var copy: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .copy)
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

    /// The "defer" asset catalog image.
    static var `defer`: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .`defer`)
#else
        .init()
#endif
    }

    /// The "deinit" asset catalog image.
    static var `deinit`: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .`deinit`)
#else
        .init()
#endif
    }

    /// The "didSet" asset catalog image.
    static var didSet: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .didSet)
#else
        .init()
#endif
    }

    /// The "discard" asset catalog image.
    static var discard: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .discard)
#else
        .init()
#endif
    }

    /// The "do" asset catalog image.
    static var `do`: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .`do`)
#else
        .init()
#endif
    }

    /// The "dynamic" asset catalog image.
    static var dynamic: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .dynamic)
#else
        .init()
#endif
    }

    /// The "each" asset catalog image.
    static var each: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .each)
#else
        .init()
#endif
    }

    /// The "else" asset catalog image.
    static var `else`: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .`else`)
#else
        .init()
#endif
    }

    /// The "enum" asset catalog image.
    static var `enum`: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .`enum`)
#else
        .init()
#endif
    }

    /// The "extension" asset catalog image.
    static var `extension`: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .`extension`)
#else
        .init()
#endif
    }

    /// The "fallthrough" asset catalog image.
    static var `fallthrough`: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .`fallthrough`)
#else
        .init()
#endif
    }

    /// The "false" asset catalog image.
    static var `false`: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .`false`)
#else
        .init()
#endif
    }

    /// The "fileprivate" asset catalog image.
    static var `fileprivate`: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .`fileprivate`)
#else
        .init()
#endif
    }

    /// The "final" asset catalog image.
    static var final: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .final)
#else
        .init()
#endif
    }

    /// The "for" asset catalog image.
    static var `for`: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .`for`)
#else
        .init()
#endif
    }

    /// The "func" asset catalog image.
    static var `func`: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .`func`)
#else
        .init()
#endif
    }

    /// The "get" asset catalog image.
    static var get: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .get)
#else
        .init()
#endif
    }

    /// The "guard" asset catalog image.
    static var `guard`: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .`guard`)
#else
        .init()
#endif
    }

    /// The "if" asset catalog image.
    static var `if`: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .`if`)
#else
        .init()
#endif
    }

    /// The "import" asset catalog image.
    static var `import`: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .`import`)
#else
        .init()
#endif
    }

    /// The "in" asset catalog image.
    static var `in`: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .`in`)
#else
        .init()
#endif
    }

    /// The "indirect" asset catalog image.
    static var indirect: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .indirect)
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

    /// The "init2" asset catalog image.
    static var init2: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .init2)
#else
        .init()
#endif
    }

    /// The "inout" asset catalog image.
    static var `inout`: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .`inout`)
#else
        .init()
#endif
    }

    /// The "internal" asset catalog image.
    static var `internal`: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .`internal`)
#else
        .init()
#endif
    }

    /// The "is" asset catalog image.
    static var `is`: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .`is`)
#else
        .init()
#endif
    }

    /// The "lazy" asset catalog image.
    static var lazy: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .lazy)
#else
        .init()
#endif
    }

    /// The "let" asset catalog image.
    static var `let`: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .`let`)
#else
        .init()
#endif
    }

    /// The "macro" asset catalog image.
    static var macro: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .macro)
#else
        .init()
#endif
    }

    /// The "mutating" asset catalog image.
    static var mutating: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .mutating)
#else
        .init()
#endif
    }

    /// The "nil" asset catalog image.
    static var `nil`: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .`nil`)
#else
        .init()
#endif
    }

    /// The "nonmutating" asset catalog image.
    static var nonmutating: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .nonmutating)
#else
        .init()
#endif
    }

    /// The "open" asset catalog image.
    static var open: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .open)
#else
        .init()
#endif
    }

    /// The "operator" asset catalog image.
    static var `operator`: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .`operator`)
#else
        .init()
#endif
    }

    /// The "optional" asset catalog image.
    static var optional: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .optional)
#else
        .init()
#endif
    }

    /// The "override" asset catalog image.
    static var override: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .override)
#else
        .init()
#endif
    }

    /// The "package" asset catalog image.
    static var package: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .package)
#else
        .init()
#endif
    }

    /// The "precedencegroup" asset catalog image.
    static var `precedencegroup`: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .`precedencegroup`)
#else
        .init()
#endif
    }

    /// The "private" asset catalog image.
    static var `private`: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .`private`)
#else
        .init()
#endif
    }

    /// The "public" asset catalog image.
    static var `public`: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .`public`)
#else
        .init()
#endif
    }

    /// The "repeat" asset catalog image.
    static var `repeat`: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .`repeat`)
#else
        .init()
#endif
    }

    /// The "required" asset catalog image.
    static var required: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .required)
#else
        .init()
#endif
    }

    /// The "rethrows" asset catalog image.
    static var `rethrows`: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .`rethrows`)
#else
        .init()
#endif
    }

    /// The "return" asset catalog image.
    static var `return`: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .`return`)
#else
        .init()
#endif
    }

    /// The "set" asset catalog image.
    static var set: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .set)
#else
        .init()
#endif
    }

    /// The "some" asset catalog image.
    static var some: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .some)
#else
        .init()
#endif
    }

    /// The "static" asset catalog image.
    static var `static`: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .`static`)
#else
        .init()
#endif
    }

    /// The "struct" asset catalog image.
    static var `struct`: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .`struct`)
#else
        .init()
#endif
    }

    /// The "subscript" asset catalog image.
    static var `subscript`: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .`subscript`)
#else
        .init()
#endif
    }

    /// The "super" asset catalog image.
    static var `super`: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .`super`)
#else
        .init()
#endif
    }

    /// The "switch" asset catalog image.
    static var `switch`: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .`switch`)
#else
        .init()
#endif
    }

    /// The "throw" asset catalog image.
    static var `throw`: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .`throw`)
#else
        .init()
#endif
    }

    /// The "throws" asset catalog image.
    static var `throws`: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .`throws`)
#else
        .init()
#endif
    }

    /// The "true" asset catalog image.
    static var `true`: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .`true`)
#else
        .init()
#endif
    }

    /// The "try" asset catalog image.
    static var `try`: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .`try`)
#else
        .init()
#endif
    }

    /// The "typealias" asset catalog image.
    static var `typealias`: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .`typealias`)
#else
        .init()
#endif
    }

    /// The "unowned" asset catalog image.
    static var unowned: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .unowned)
#else
        .init()
#endif
    }

    /// The "var" asset catalog image.
    static var `var`: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .`var`)
#else
        .init()
#endif
    }

    /// The "weak" asset catalog image.
    static var weak: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .weak)
#else
        .init()
#endif
    }

    /// The "where" asset catalog image.
    static var `where`: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .`where`)
#else
        .init()
#endif
    }

    /// The "while" asset catalog image.
    static var `while`: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .`while`)
#else
        .init()
#endif
    }

    /// The "willSet" asset catalog image.
    static var willSet: UIKit.UIImage {
#if !os(watchOS)
        .init(resource: .willSet)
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

