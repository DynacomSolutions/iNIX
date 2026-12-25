import SwiftSyntax
import SwiftSyntaxBuilder
import SwiftSyntaxMacros

// Schema macros: @AppIntent/@AppEntity/@AppEnum(schema:), @AssistantIntent/@AssistantEntity/@AssistantEnum(schema:).
//
// Evidence (3.INIX-097, docs/research/inix-085-apple-macros.md section 8):
// - The SDK interfaces declare the roles and names only: `@attached(extension, conformances: ..., names: named(__appSchemaEntity))`
//   plus `@attached(memberAttribute)` for intents and entities. Every schema key path hides its identifier behind `some AppSchemaIntent`.
// - Apple's sample code uses the macros on types that declare no AppEntity/AppIntent conformance and no @Property/@Parameter
//   (https://developer.apple.com/documentation/appintents/making-actions-and-content-discoverable-by-apple-intelligence),
//   and states that the macro "generates protocol conformance and validates that your type satisfies the schema's requirements".
// GUESS: the exact text of Apple's expansion is unpublished. Here: the extension adds only the base conformances the compiler
// reports as missing (AppIntent/AssistantSchemaIntent, AppEntity/AssistantSchemaEntity, AppEnum/AssistantSchemaEnum) and one static
// `__appSchema*`/`__assistantSchema*` member that repeats the key path; protocols such as OpenIntent stay the author's, as in Apple's templates.

enum SchemaKind {
    case intent, entity, enumeration

    var noun: String { switch self { case .intent: "intent"; case .entity: "entity"; case .enumeration: "enumeration" } }
}

/// What differs between the six macros.
struct SchemaFlavour {
    let macro: String
    let kind: SchemaKind
    /// Module-qualified root the key path hangs off, e.g. `AppIntents.AppSchema.Intent` (`AppIntents.AppSchema.Intent.photos.openAsset`).
    let root: String
    /// Member written into the extension and its protocol type.
    let member: String
    let memberType: String
    /// Conformances the macro may add; anything else in the declaration's `conformances:` list is the author's choice.
    let addable: Set<String>
}

extension SchemaFlavour {
    static let appIntent = SchemaFlavour(macro: "AppIntent", kind: .intent, root: "AppIntents.AppSchema.Intent",
        member: "__appSchemaIntent", memberType: "AppIntents.AppSchemaIntent", addable: ["AppIntent", "AssistantSchemaIntent"])
    static let appEntity = SchemaFlavour(macro: "AppEntity", kind: .entity, root: "AppIntents.AppSchema.Entity",
        member: "__appSchemaEntity", memberType: "AppIntents.AppSchemaEntity", addable: ["AppEntity", "AssistantSchemaEntity"])
    static let appEnum = SchemaFlavour(macro: "AppEnum", kind: .enumeration, root: "AppIntents.AppSchema.Enum",
        member: "__appSchemaEnum", memberType: "AppIntents.AppSchemaEnum", addable: ["AppEnum", "AssistantSchemaEnum"])
    // The Assistant* spellings are deprecated in the SDK; their schema types live in AssistantSchemas.
    static let assistantIntent = SchemaFlavour(macro: "AssistantIntent", kind: .intent, root: "AppIntents.AssistantSchemas.IntentSchema",
        member: "__assistantSchemaIntent", memberType: "AppIntents.AssistantSchemas.Intent", addable: ["AssistantSchemaIntent"])
    static let assistantEntity = SchemaFlavour(macro: "AssistantEntity", kind: .entity, root: "AppIntents.AssistantSchemas.EntitySchema",
        member: "__assistantSchemaEntity", memberType: "AppIntents.AssistantSchemas.Entity", addable: ["AppEntity", "AssistantSchemaEntity"])
    static let assistantEnum = SchemaFlavour(macro: "AssistantEnum", kind: .enumeration, root: "AppIntents.AssistantSchemas.EnumSchema",
        member: "__assistantSchemaEnum", memberType: "AppIntents.AssistantSchemas.Enum", addable: ["AssistantSchemaEnum"])
}

/// `schema: .photos.openAsset` -> ("photos.openAsset", ".photos.openAsset").
private func schemaKey(_ node: AttributeSyntax, _ f: SchemaFlavour) throws -> (key: String, text: String) {
    let hint = "'@\(f.macro)(schema:)' needs a schema key path such as '.photos.openAsset'"
    guard case .argumentList(let args)? = node.arguments, let a = args.first, a.label?.text == "schema", args.count == 1,
          let leaf = a.expression.as(MemberAccessExprSyntax.self), leaf.base != nil,
          let dom = leaf.base?.as(MemberAccessExprSyntax.self), dom.base == nil
    else { throw macroError(hint, at: node) }
    return ("\(dom.declName.baseName.text).\(leaf.declName.baseName.text)", a.expression.trimmedDescription)
}

private func memberNames(_ declaration: some DeclGroupSyntax) -> Set<String> {
    var names = Set<String>()
    for m in declaration.memberBlock.members {
        guard let v = m.decl.as(VariableDeclSyntax.self), !v.modifiers.has(.static), !v.modifiers.has(.class) else { continue }
        for b in v.bindings { if let id = b.pattern.as(IdentifierPatternSyntax.self) { names.insert(id.identifier.text) } }
    }
    return names
}

/// Declaration kind must match the macro: enumeration schemas on enums, intent and entity schemas on nominal non-enum types.
private func checkKind(_ declaration: some DeclGroupSyntax, _ f: SchemaFlavour, _ node: AttributeSyntax) throws {
    let isEnum = declaration.is(EnumDeclSyntax.self)
    if f.kind == .enumeration && !isEnum {
        throw macroError("'@\(f.macro)(schema:)' can only be applied to an enum; intent and entity schemas use '@AppIntent' and '@AppEntity'", at: node)
    }
    if f.kind != .enumeration && (isEnum || declaration.is(ExtensionDeclSyntax.self) || declaration.is(ProtocolDeclSyntax.self)) {
        throw macroError("'@\(f.macro)(schema:)' declares an \(f.kind.noun) schema and cannot be applied to \(isEnum ? "an enum" : "this declaration"); enumeration schemas use '@AppEnum'", at: node)
    }
}

private func checkRequired(_ declaration: some DeclGroupSyntax, _ key: String, _ f: SchemaFlavour, _ node: AttributeSyntax) throws {
    guard f.kind != .enumeration, let required = schemaRequirements[key] else { return }
    let have = memberNames(declaration)
    let missing = required.filter { !have.contains($0) }
    if !missing.isEmpty {
        throw macroError("schema '.\(key)' requires \(missing.count == 1 ? "property" : "properties") \(missing.map { "'\($0)'" }.joined(separator: ", ")), which this type does not declare", at: node)
    }
}

struct SchemaExtension {
    static func expand(_ f: SchemaFlavour, node: AttributeSyntax, declaration: some DeclGroupSyntax, type: some TypeSyntaxProtocol,
                       protocols: [TypeSyntax]) throws -> [ExtensionDeclSyntax] {
        let (key, text) = try schemaKey(node, f)
        try checkKind(declaration, f, node)
        try checkRequired(declaration, key, f, node)
        let add = protocols.map { $0.trimmedDescription }.filter { f.addable.contains($0.split(separator: ".").last.map(String.init) ?? $0) }
        let conf = add.isEmpty ? "" : ": " + add.map { "AppIntents.\($0.split(separator: ".").last!)" }.joined(separator: ", ")
        let a = accessPrefix(of: declaration.as(StructDeclSyntax.self)?.modifiers ?? declaration.as(ClassDeclSyntax.self)?.modifiers
                             ?? declaration.as(EnumDeclSyntax.self)?.modifiers ?? [])
        let ext: DeclSyntax = """
            extension \(type.trimmed)\(raw: conf) {
                \(raw: a)static var \(raw: f.member): some \(raw: f.memberType) { \(raw: f.root)\(raw: text) }
            }
            """
        return [ext.cast(ExtensionDeclSyntax.self)]
    }

    /// `@EntityProperty` (stored), `@ComputedProperty` (computed) or `@IntentParameter` on the members the schema requires.
    static func attributes(_ f: SchemaFlavour, node: AttributeSyntax, member: some DeclSyntaxProtocol) throws -> [AttributeSyntax] {
        guard let (key, _) = try? schemaKey(node, f), let required = schemaRequirements[key],
              let v = member.as(VariableDeclSyntax.self), v.bindingSpecifier.tokenKind == .keyword(.var),
              !v.modifiers.has(.static), !v.modifiers.has(.class), v.bindings.count == 1, let b = v.bindings.first,
              let id = b.pattern.as(IdentifierPatternSyntax.self), required.contains(id.identifier.text),
              !["id", "displayRepresentation"].contains(id.identifier.text)
        else { return [] }
        let own: Set = ["Property", "EntityProperty", "ComputedProperty", "DeferredProperty", "Parameter", "IntentParameter"]
        for case .attribute(let a) in v.attributes where own.contains(a.attributeName.trimmedDescription.split(separator: ".").last.map(String.init) ?? "") {
            return []
        }
        let computed = b.accessorBlock != nil
        switch f.kind {
        case .intent: return computed ? [] : ["@AppIntents.IntentParameter"]
        case .entity: return [computed ? "@AppIntents.ComputedProperty" : "@AppIntents.EntityProperty"]
        case .enumeration: return []
        }
    }
}

private func extensionExpansion(_ f: SchemaFlavour, _ node: AttributeSyntax, _ declaration: some DeclGroupSyntax,
                                _ type: some TypeSyntaxProtocol, _ protocols: [TypeSyntax]) throws -> [ExtensionDeclSyntax] {
    try SchemaExtension.expand(f, node: node, declaration: declaration, type: type, protocols: protocols)
}

public struct AppIntentMacro: ExtensionMacro, MemberAttributeMacro {
    public static func expansion(of node: AttributeSyntax, attachedTo d: some DeclGroupSyntax, providingExtensionsOf t: some TypeSyntaxProtocol,
                                 conformingTo p: [TypeSyntax], in c: some MacroExpansionContext) throws -> [ExtensionDeclSyntax] {
        try extensionExpansion(.appIntent, node, d, t, p)
    }
    public static func expansion(of node: AttributeSyntax, attachedTo d: some DeclGroupSyntax, providingAttributesFor m: some DeclSyntaxProtocol,
                                 in c: some MacroExpansionContext) throws -> [AttributeSyntax] {
        try SchemaExtension.attributes(.appIntent, node: node, member: m)
    }
}

public struct AppEntityMacro: ExtensionMacro, MemberAttributeMacro {
    public static func expansion(of node: AttributeSyntax, attachedTo d: some DeclGroupSyntax, providingExtensionsOf t: some TypeSyntaxProtocol,
                                 conformingTo p: [TypeSyntax], in c: some MacroExpansionContext) throws -> [ExtensionDeclSyntax] {
        try extensionExpansion(.appEntity, node, d, t, p)
    }
    public static func expansion(of node: AttributeSyntax, attachedTo d: some DeclGroupSyntax, providingAttributesFor m: some DeclSyntaxProtocol,
                                 in c: some MacroExpansionContext) throws -> [AttributeSyntax] {
        try SchemaExtension.attributes(.appEntity, node: node, member: m)
    }
}

public struct AppEnumMacro: ExtensionMacro {
    public static func expansion(of node: AttributeSyntax, attachedTo d: some DeclGroupSyntax, providingExtensionsOf t: some TypeSyntaxProtocol,
                                 conformingTo p: [TypeSyntax], in c: some MacroExpansionContext) throws -> [ExtensionDeclSyntax] {
        try extensionExpansion(.appEnum, node, d, t, p)
    }
}

public struct AssistantIntentMacros: ExtensionMacro, MemberAttributeMacro {
    public static func expansion(of node: AttributeSyntax, attachedTo d: some DeclGroupSyntax, providingExtensionsOf t: some TypeSyntaxProtocol,
                                 conformingTo p: [TypeSyntax], in c: some MacroExpansionContext) throws -> [ExtensionDeclSyntax] {
        try extensionExpansion(.assistantIntent, node, d, t, p)
    }
    public static func expansion(of node: AttributeSyntax, attachedTo d: some DeclGroupSyntax, providingAttributesFor m: some DeclSyntaxProtocol,
                                 in c: some MacroExpansionContext) throws -> [AttributeSyntax] {
        try SchemaExtension.attributes(.assistantIntent, node: node, member: m)
    }
}

public struct AssistantEntityMacros: ExtensionMacro, MemberAttributeMacro {
    public static func expansion(of node: AttributeSyntax, attachedTo d: some DeclGroupSyntax, providingExtensionsOf t: some TypeSyntaxProtocol,
                                 conformingTo p: [TypeSyntax], in c: some MacroExpansionContext) throws -> [ExtensionDeclSyntax] {
        try extensionExpansion(.assistantEntity, node, d, t, p)
    }
    public static func expansion(of node: AttributeSyntax, attachedTo d: some DeclGroupSyntax, providingAttributesFor m: some DeclSyntaxProtocol,
                                 in c: some MacroExpansionContext) throws -> [AttributeSyntax] {
        try SchemaExtension.attributes(.assistantEntity, node: node, member: m)
    }
}

public struct AssistantEnumMacros: ExtensionMacro {
    public static func expansion(of node: AttributeSyntax, attachedTo d: some DeclGroupSyntax, providingExtensionsOf t: some TypeSyntaxProtocol,
                                 conformingTo p: [TypeSyntax], in c: some MacroExpansionContext) throws -> [ExtensionDeclSyntax] {
        try extensionExpansion(.assistantEnum, node, d, t, p)
    }
}

/// `@_ModelDelegationIntent` (internal SDK macro, iOS/macOS/visionOS 27).
/// The interface gives: members `prompt`, `conversationIdentifier`, `configuration`; extension conforming to `_ModelDelegationIntent`
/// with `perform`. No public sample exists. GUESS: member types (`IntentPrompt`, `String?`, `_ModelDelegationConfiguration`, taken from the
/// SDK types of the same names) and that `perform` calls an author-written `func respond() async throws` and completes.
public struct ModelDelegationIntentMacro: MemberMacro, ExtensionMacro {
    public static func expansion(of node: AttributeSyntax, providingMembersOf declaration: some DeclGroupSyntax, conformingTo protocols: [TypeSyntax],
                                 in context: some MacroExpansionContext) throws -> [DeclSyntax] {
        guard declaration.is(StructDeclSyntax.self) || declaration.is(ClassDeclSyntax.self) else {
            throw macroError("'@_ModelDelegationIntent' can only be applied to a struct or class", at: node)
        }
        let have = memberNames(declaration)
        let a = accessPrefix(of: declaration.as(StructDeclSyntax.self)?.modifiers ?? declaration.as(ClassDeclSyntax.self)?.modifiers ?? [])
        var out: [DeclSyntax] = []
        for (name, type) in [("prompt", "AppIntents.IntentPrompt"), ("conversationIdentifier", "String?"),
                             ("configuration", "AppIntents._ModelDelegationConfiguration")] where !have.contains(name) {
            out.append("@AppIntents.IntentParameter \(raw: a)var \(raw: name): \(raw: type)")
        }
        return out
    }

    public static func expansion(of node: AttributeSyntax, attachedTo declaration: some DeclGroupSyntax, providingExtensionsOf type: some TypeSyntaxProtocol,
                                 conformingTo protocols: [TypeSyntax], in context: some MacroExpansionContext) throws -> [ExtensionDeclSyntax] {
        let hasRespond = declaration.memberBlock.members.contains {
            $0.decl.as(FunctionDeclSyntax.self)?.name.text == "respond"
        }
        guard hasRespond else {
            throw macroError("'@_ModelDelegationIntent' requires 'func respond() async throws', which 'perform()' calls", at: node)
        }
        let a = accessPrefix(of: declaration.as(StructDeclSyntax.self)?.modifiers ?? declaration.as(ClassDeclSyntax.self)?.modifiers ?? [])
        let ext: DeclSyntax = """
            extension \(type.trimmed): AppIntents._ModelDelegationIntent {
                \(raw: a)func perform() async throws -> some AppIntents.IntentResult & AppIntents.ReturnsValue<AppIntents._ModelDelegationResult> {
                    try await respond()
                    return .result(value: .complete())
                }
            }
            """
        return [ext.cast(ExtensionDeclSyntax.self)]
    }
}
