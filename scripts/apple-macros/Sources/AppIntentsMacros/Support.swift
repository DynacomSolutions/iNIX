import SwiftDiagnostics
import SwiftSyntax

struct MacroMessage: DiagnosticMessage {
    let message: String
    let severity: DiagnosticSeverity
    var diagnosticID: MessageID { MessageID(domain: "AppleMacros", id: message) }
    init(_ message: String, severity: DiagnosticSeverity = .error) {
        self.message = message
        self.severity = severity
    }
}

func macroError(_ message: String, at node: some SyntaxProtocol) -> DiagnosticsError {
    DiagnosticsError(diagnostics: [Diagnostic(node: Syntax(node), message: MacroMessage(message))])
}

extension DeclModifierListSyntax {
    func has(_ keyword: Keyword) -> Bool { contains { $0.name.tokenKind == .keyword(keyword) } }
}

extension AttributeListSyntax {
    /// First attribute whose (unqualified) name is `name`.
    func attribute(named name: String) -> AttributeSyntax? {
        for element in self {
            if case .attribute(let attr) = element,
               let ident = attr.attributeName.as(IdentifierTypeSyntax.self), ident.name.text == name {
                return attr
            }
        }
        return nil
    }
}

/// Access modifier to repeat on generated members so they witness protocol requirements.
func accessPrefix(of modifiers: DeclModifierListSyntax) -> String {
    if modifiers.has(.public) || modifiers.has(.open) { return "public " }
    if modifiers.has(.package) { return "package " }
    return ""
}

extension LabeledExprSyntax {
    /// Argument source without its trailing comma, for re-joining.
    var text: String { with(\.trailingComma, nil).trimmedDescription }
}
