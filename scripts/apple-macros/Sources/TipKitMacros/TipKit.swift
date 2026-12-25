import FoundationMacros
import SwiftSyntax
import SwiftSyntaxBuilder
import SwiftSyntaxMacros

/// `@Parameter static var ready: Bool = false` stores a `Tips.Parameter` in the peer `$ready`.
public struct ParameterMacro: AccessorMacro, PeerMacro {
    private static func parts(_ declaration: some DeclSyntaxProtocol, _ node: AttributeSyntax) throws -> (String, PatternBindingSyntax) {
        guard let v = declaration.as(VariableDeclSyntax.self), v.bindingSpecifier.tokenKind == .keyword(.var),
              v.bindings.count == 1, let b = v.bindings.first, let id = b.pattern.as(IdentifierPatternSyntax.self),
              b.accessorBlock == nil
        else { throw macroError("'@Parameter' can only be applied to a single stored 'var' property", at: node) }
        guard v.modifiers.has(.static) else { throw macroError("'@Parameter' can only be applied to a static property", at: node) }
        guard b.initializer != nil else { throw macroError("'@Parameter' requires an initial value", at: b) }
        return (id.identifier.text, b)
    }

    public static func expansion(
        of node: AttributeSyntax, providingAccessorsOf declaration: some DeclSyntaxProtocol, in context: some MacroExpansionContext
    ) throws -> [AccessorDeclSyntax] {
        let (name, _) = try parts(declaration, node)
        return ["get { Self.$\(raw: name).wrappedValue }", "set { Self.$\(raw: name).wrappedValue = newValue }"]
    }

    public static func expansion(
        of node: AttributeSyntax, providingPeersOf declaration: some DeclSyntaxProtocol, in context: some MacroExpansionContext
    ) throws -> [DeclSyntax] {
        let (name, b) = try parts(declaration, node)
        let v = declaration.as(VariableDeclSyntax.self)!
        let generic = b.typeAnnotation.map { "<\($0.type.trimmedDescription)>" } ?? ""
        var args = ["Self.self", "\"\(name)\"", b.initializer!.value.trimmedDescription]
        if case .argumentList(let l) = node.arguments { args += l.map { $0.text } }
        let access = accessPrefix(of: v.modifiers)
        return ["nonisolated(unsafe) \(raw: access)static var $\(raw: name) = TipKit.Tips.Parameter\(raw: generic)(\(raw: args.joined(separator: ", ")))"]
    }
}

/// `#Rule(Self.$ready) { $0 == true }`: the closure goes through the Foundation #Predicate rewriter
/// (built for Apple's Foundation) and is handed to the matching `Tips.Rule` initialiser.
public struct RuleMacro: SwiftSyntaxMacros.ExpressionMacro {
    public static func expansion(
        of node: some FreestandingMacroExpansionSyntax, in context: some MacroExpansionContext
    ) throws -> ExprSyntax {
        var inputs = Array(node.arguments)
        var closure = node.trailingClosure
        if closure == nil, let last = inputs.last, let c = last.expression.as(ClosureExprSyntax.self) {
            closure = c
            inputs.removeLast()
        }
        guard let closure else { throw macroError("'#Rule' requires a trailing closure", at: node) }
        guard inputs.count == 1 else {
            // GUESS: Apple's macro accepts several inputs through a parameter pack; the public Rule initialisers take one.
            throw macroError("'#Rule' currently supports exactly one parameter or event", at: node)
        }
        let fake = MacroExpansionExprSyntax(macroName: .identifier("Predicate"), arguments: [], trailingClosure: closure)
        let predicate = try FoundationMacros.PredicateMacro.expansion(of: fake, in: context)
        guard let call = predicate.as(FunctionCallExprSyntax.self), let translated = call.arguments.first?.expression else {
            throw macroError("'#Rule' could not translate its closure", at: node)
        }
        return "TipKit.Tips.Rule(\(inputs[0].expression.trimmed), \(translated))"
    }
}
