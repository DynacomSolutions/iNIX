import SwiftDiagnostics
import SwiftSyntax
import SwiftSyntaxBuilder
import SwiftSyntaxMacros

/// `#Preview` with a SwiftUI body (3.INIX-572): `PreviewsMacros.SwiftUIView`, which SwiftUI declares for `#Preview(_:traits:body:)` with a
/// `@ViewBuilder` body. The xtool bundle's OpenAppleMacrosServer expands it to nothing, so a SwiftUI preview registered no preview type on Linux.
/// Written from Apple's expansion text, dumped with `-dump-macro-expansions` by Xcode 26 and Xcode 27 (`scripts/apple-macros/oracle572.sh`,
/// `docs/research/inix-572-swiftui-preview-macro.md`). The registry type is the one of KitViewMacro (`PreviewExpansion.swift`); inside the
/// `Preview` closure Apple passes the body to a local `@SwiftUI.ViewBuilder` function. With `@Previewable` declarations in the body, Apple writes
/// a local `View` instead: the `@Previewable` declarations, without that attribute, become its properties and the other statements its `body`.
public struct SwiftUIView: DeclarationMacro {
    public static var propagateFreestandingMacroAttributes: Bool { false }
    public static var propagateFreestandingMacroModifiers: Bool { false }

    public static func expansion(of node: some FreestandingMacroExpansionSyntax, in context: some MacroExpansionContext) throws -> [DeclSyntax] {
        try PreviewExpansion.expand(node, in: context, macro: "SwiftUIView") { body in
            let items = Array(body.closure.statements)
            if items.contains(where: isPreviewable) {
                return previewable(items)
            }
            return """
                func __b_buildView(@SwiftUI.ViewBuilder body: () -> any SwiftUI.View) -> any SwiftUI.View {
                    body()
                }
                return __b_buildView \(body.text)
                """
        }
    }

    /// A `@Previewable` declaration (the attribute's name as written, plain or `PreviewsMacros.`/`SwiftUI.` qualified).
    static func isPreviewable(_ item: CodeBlockItemSyntax) -> Bool {
        guard let v = item.item.as(VariableDeclSyntax.self) else { return false }
        return v.attributes.contains { attr in
            guard let a = attr.as(AttributeSyntax.self) else { return false }
            let n = a.attributeName.trimmedDescription
            return n == "Previewable" || n.hasSuffix(".Previewable")
        }
    }

    /// The local View that Apple writes for a body with `@Previewable` declarations. The declarations lose `@Previewable` and their own leading
    /// trivia and are separated by an empty line. The other statements keep their trivia (comments included) and their source lines, moved right by
    /// 4 columns inside the wrapper (20 in the expansion for a top-level `#Preview`, as Apple's text has); a statement written on the line of the
    /// previous token starts a new line at the column of `var body` (16), as in Apple's text.
    static func previewable(_ items: [CodeBlockItemSyntax]) -> String {
        var props: [String] = [], stmts = ""
        for item in items {
            if isPreviewable(item), let v = item.item.as(VariableDeclSyntax.self) {
                let kept = v.attributes.filter { attr in
                    guard let a = attr.as(AttributeSyntax.self) else { return true }
                    let n = a.attributeName.trimmedDescription
                    return !(n == "Previewable" || n.hasSuffix(".Previewable"))
                }
                props.append(text(of: v.with(\.attributes, AttributeListSyntax(kept)).with(\.leadingTrivia, []), relativeTo: item))
            } else {
                // A statement on the line of the previous token (`{ @Previewable ...; Text(n) }`) starts a line at the base indentation.
                let t = item.with(\.trailingTrivia, []).description
                stmts += item.leadingTrivia.contains(where: \.isNewline) ? t : "\n" + t.drop { $0 == " " }
            }
        }
        let body = stmts.split(separator: "\n", omittingEmptySubsequences: false).enumerated()
            .map { i, l in i == 0 || l.isEmpty ? String(l) : "    " + l }.joined(separator: "\n")
        return """
            struct __P_Previewable_Transform_Wrapper: SwiftUI.View {
            \(PreviewExpansion.indent(props.joined(separator: "\n\n"), 4))

                var body: some SwiftUI.View {\(body)
                }
            }
            return __P_Previewable_Transform_Wrapper()
            """
    }

    /// The trimmed text of `node`, its lines after the first moved left by the column of `item` in the source, so it starts at column 0.
    static func text(of node: some SyntaxProtocol, relativeTo item: CodeBlockItemSyntax) -> String {
        let column = item.leadingTrivia.pieces.reversed().prefix { if case .spaces = $0 { return true }; return false }
            .reduce(0) { n, p in if case .spaces(let k) = p { return n + k }; return n }
        let lines = node.trimmedDescription.split(separator: "\n", omittingEmptySubsequences: false)
        return ([String(lines[0])] + lines.dropFirst().map { l in
            let lead = l.prefix { $0 == " " }.count
            return String(l.dropFirst(min(lead, column)))
        }).joined(separator: "\n")
    }
}
