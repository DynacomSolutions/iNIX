import SwiftSyntax
import SwiftSyntaxBuilder
import SwiftSyntaxMacros

/// `@ComputedProperty` / `@DeferredProperty` on an entity property.
/// Peers: `_name` (the `EntityProperty`) and `$name` (its projection). The accessor keeps the user's getter.
/// The peer uses the public `EntityProperty(identifier:title:getter:)` / `getSetter:` / `asyncGetter:` initialisers.
/// GUESS: Apple's own expansion is not published; only the compile and link result is checked, not what the runtime does with it.
public struct EntityPropertyMacro: AccessorMacro, PeerMacro {
    private static func parts(_ declaration: some DeclSyntaxProtocol, _ node: AttributeSyntax) throws
        -> (name: String, type: TypeSyntax, getter: AccessorDeclSyntax?, body: CodeBlockItemListSyntax?, v: VariableDeclSyntax) {
        guard let v = declaration.as(VariableDeclSyntax.self), v.bindingSpecifier.tokenKind == .keyword(.var),
              v.bindings.count == 1, let b = v.bindings.first, let id = b.pattern.as(IdentifierPatternSyntax.self),
              let ty = b.typeAnnotation?.type, let block = b.accessorBlock
        else { throw macroError("'@\(node.attributeName.trimmedDescription)' requires a computed 'var' property with an explicit type", at: node) }
        switch block.accessors {
        case .getter(let body): return (id.identifier.text, ty, nil, body, v)
        case .accessors(let list):
            guard let g = list.first(where: { $0.accessorSpecifier.tokenKind == .keyword(.get) }) else {
                throw macroError("'@\(node.attributeName.trimmedDescription)' requires a getter", at: node)
            }
            return (id.identifier.text, ty, g, g.body?.statements, v)
        }
    }

    /// The user's own getter stays; Swift rejects a second `get`, so no accessor is generated.
    public static func expansion(
        of node: AttributeSyntax, providingAccessorsOf declaration: some DeclSyntaxProtocol, in context: some MacroExpansionContext
    ) throws -> [AccessorDeclSyntax] {
        _ = try parts(declaration, node)
        return []
    }

    public static func expansion(
        of node: AttributeSyntax, providingPeersOf declaration: some DeclSyntaxProtocol, in context: some MacroExpansionContext
    ) throws -> [DeclSyntax] {
        let p = try parts(declaration, node)
        let deferred = node.attributeName.trimmedDescription == "DeferredProperty"
        // Argument order of the public EntityProperty initialisers: identifier, title, indexingKey/customIndexingKey, getter.
        var args = ["identifier: \"\(p.name)\""]
        if case .argumentList(let l) = node.arguments {
            for label in ["title", "indexingKey", "customIndexingKey"] {
                if let a = l.first(where: { $0.label?.text == label }) { args.append(a.text) }
            }
        }
        let hasSetter: Bool = {
            guard let b = p.v.bindings.first, case .accessors(let list)? = b.accessorBlock?.accessors else { return false }
            return list.contains { $0.accessorSpecifier.tokenKind == .keyword(.set) }
        }()
        if deferred {
            args.append("asyncGetter: { (entity: Self) in try await entity.\(p.name) }")
        } else {
            args.append("\(hasSetter ? "getSetter" : "getter"): \\Self.\(p.name)")
        }
        let ty = p.type.trimmedDescription
        return [
            "private let _\(raw: p.name) = AppIntents.EntityProperty<\(raw: ty)>(\(raw: args.joined(separator: ", ")))",
            "var $\(raw: p.name): AppIntents.EntityProperty<\(raw: ty)> { _\(raw: p.name) }",
        ]
    }
}

public struct _UnionValueMacro: ExtensionMacro {
    public static func expansion(
        of node: AttributeSyntax, attachedTo declaration: some DeclGroupSyntax,
        providingExtensionsOf type: some TypeSyntaxProtocol, conformingTo protocols: [TypeSyntax],
        in context: some MacroExpansionContext
    ) throws -> [ExtensionDeclSyntax] {
        guard let e = declaration.as(EnumDeclSyntax.self) else {
            throw macroError("'@UnionValue' can only be applied to an enum", at: node)
        }
        var cases: [(String, String)] = []
        for m in e.memberBlock.members {
            guard let c = m.decl.as(EnumCaseDeclSyntax.self) else { continue }
            for el in c.elements {
                guard let params = el.parameterClause?.parameters, params.count == 1, let p = params.first, p.firstName == nil else {
                    throw macroError("'@UnionValue' cases must have exactly one unlabelled associated value", at: el)
                }
                cases.append((el.name.text, p.type.trimmedDescription))
            }
        }
        if cases.isEmpty { throw macroError("'@UnionValue' requires at least one case", at: node) }
        let caseDecls = cases.map { "case \($0.0)" }.joined(separator: "\n")
        let types = cases.map { "\($0.1).self" }.joined(separator: ", ")
        let switchArms = cases.map { "case .\($0.0)(let value): return value" }.joined(separator: "\n")
        let a = accessPrefix(of: e.modifiers)
        // GUESS: the Specification typealias and empty resolver are the plainest conforming choice, not Apple's.
        let ext: DeclSyntax = """
            extension \(type.trimmed): AppIntents._IntentValueRepresentable, AppIntents.AppUnionValue {
                \(raw: a)enum Cases: String, AppIntents.AppUnionValueCasesProviding {
                    \(raw: a)typealias UnionValue = \(type.trimmed)
                    \(raw: caseDecls)
                }
                \(raw: a)typealias Specification = AppIntents.EmptyResolverSpecification<\(type.trimmed)>
                \(raw: a)static var defaultResolverSpecification: Specification { Specification() }
                \(raw: a)static var allIntentValueTypes: [any AppIntents._IntentValue.Type] { [\(raw: types)] }
                \(raw: a)var asIntentValue: any AppIntents._IntentValue {
                    switch self {
                    \(raw: switchArms)
                    }
                }
            }
            """
        return [ext.cast(ExtensionDeclSyntax.self)]
    }
}
