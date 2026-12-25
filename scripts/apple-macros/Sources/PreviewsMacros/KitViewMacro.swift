import Foundation
import SwiftBasicFormat
import SwiftDiagnostics
import SwiftSyntax
import SwiftSyntaxBuilder
import SwiftSyntaxMacros

/// `#Preview` with a UIKit or AppKit body (3.INIX-556): `PreviewsMacros.KitViewMacro`, which UIKit and AppKit declare for bodies that return
/// `UIView`/`UIViewController` or `NSView`/`NSViewController`. Written from the public interfaces and from Apple's expansion text, dumped with
/// `-dump-macro-expansions` by Xcode 26 and Xcode 27 (`scripts/apple-macros/oracle556.sh`, `docs/research/inix-556-kit-preview-macro.md`).
/// The bundle's OpenAppleMacrosServer still serves every other `PreviewsMacros` type; macro_dispatch.py routes only the types listed in
/// make_macro_bundle.py TYPES here.
///
/// Apple's expansion is one `PreviewRegistry` type. Its `makePreview()` calls `DeveloperToolsSupport.Preview` with the macro's own arguments
/// (name, traits) as written, and wraps the body closure, as written, in a local one-element result builder. The closure is interpolated as
/// syntax, so its lines take the indentation of the line it lands on, and the macro host's BasicFormat pass then breaks single-line nested
/// closures as Apple's output does. Apple accepts the macro outside file scope too (in a type, in a function); so does this.
/// Xcode 27 (27A266a) differs from Xcode 26 (17A324) in two words: `nonisolated struct` and `@MainActor static func makePreview()`. The Xcode 27
/// form is the default, since the Linux toolchain builds against the Xcode 27 SDK; `INIX_PREVIEWS_MACROS_XCODE=26` in the plugin's environment
/// gives the Xcode 26 form. The frontend starts plugin servers with an empty environment, so it is set in the bundle's macro-dispatch.json
/// (`make_macro_bundle.py --previews-xcode 26`), which macro_dispatch.py passes to its backends.
/// 3.INIX-572: the body may also be the labelled `body:` argument (`#Preview("Name", body: { ... })`). Apple then keeps the argument list as
/// written and puts the wrapped closure in place of the `body:` closure (`PreviewExpansion.swift`).
public struct KitViewMacro: DeclarationMacro {
    // Apple's expansion does not repeat the macro's own attributes (`@available(iOS 17, *) #Preview`) on the registry type.
    public static var propagateFreestandingMacroAttributes: Bool { false }
    public static var propagateFreestandingMacroModifiers: Bool { false }

    public static func expansion(of node: some FreestandingMacroExpansionSyntax, in context: some MacroExpansionContext) throws -> [DeclSyntax] {
        try PreviewExpansion.expand(node, in: context, macro: "KitViewMacro") { body in
            """
            @resultBuilder struct __B_Builder<Content> {
                static func buildBlock(_ content: Content) -> Content { content }
            }
            func __b_buildContent<Content>(@__B_Builder<Content> build: () -> Content) -> Content {
                build()
            }
            return __b_buildContent \(body.text)
            """
        }
    }
}

struct PreviewMessage: DiagnosticMessage {
    let message: String
    var severity: DiagnosticSeverity { .error }
    var diagnosticID: MessageID { MessageID(domain: "PreviewsMacros", id: message) }
    init(_ message: String) { self.message = message }
}
