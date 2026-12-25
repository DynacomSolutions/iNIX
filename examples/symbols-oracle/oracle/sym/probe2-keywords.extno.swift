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

