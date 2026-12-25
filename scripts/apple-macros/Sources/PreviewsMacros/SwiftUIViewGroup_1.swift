import SwiftDiagnostics
import SwiftSyntax
import SwiftSyntaxMacros

/// `#Preview(_:traits:arguments:body:)` (3.INIX-572): `PreviewsMacros.SwiftUIViewGroup_1`, which the Xcode 27 SDK's SwiftUI declares for a
/// body that takes one of the `arguments` (iOS 26.0, macOS 27.0, tvOS 26.0, watchOS 26.0 and visionOS 26.0 and later). The Xcode 26 SDK has no
/// such overload. Written from Apple's expansion text, dumped with `-dump-macro-expansions` by Xcode 27 (`scripts/apple-macros/oracle572.sh`,
/// `docs/research/inix-572-swiftui-preview-macro.md`): the registry type is the one of the other `#Preview` macros, and `makePreview()` calls
/// `DeveloperToolsSupport.Preview` with the macro's arguments and the body closure, both as written, with no local builder function.
/// A body with `@Previewable` declarations is refused: Apple's text for that shape has not been captured.
public struct SwiftUIViewGroup_1: DeclarationMacro {
    public static var propagateFreestandingMacroAttributes: Bool { false }
    public static var propagateFreestandingMacroModifiers: Bool { false }

    public static func expansion(of node: some FreestandingMacroExpansionSyntax, in context: some MacroExpansionContext) throws -> [DeclSyntax] {
        try PreviewExpansion.expand(node, in: context, macro: "SwiftUIViewGroup_1") { body in
            if body.closure.statements.contains(where: SwiftUIView.isPreviewable) {
                throw DiagnosticsError(diagnostics: [Diagnostic(node: Syntax(node), message: PreviewMessage(
                    "PreviewsMacros.SwiftUIViewGroup_1 (Linux plugin, 3.INIX-572): @Previewable in a #Preview(arguments:) body is not supported"))])
            }
            return nil
        }
    }
}
