import SwiftCompilerPlugin
import SwiftSyntax
import SwiftSyntaxMacros

public struct StringifyMacro: ExpressionMacro {
    public static func expansion(
        of node: some FreestandingMacroExpansionSyntax,
        in context: some MacroExpansionContext
    ) throws -> ExprSyntax {
        guard let arg = node.arguments.first?.expression else { fatalError("missing argument") }
        return "(\(arg), \(literal: arg.description))"
    }
}

@main
struct Plugin: CompilerPlugin {
    let providingMacros: [Macro.Type] = [StringifyMacro.self]
}
