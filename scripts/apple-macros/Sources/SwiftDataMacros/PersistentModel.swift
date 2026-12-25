import SwiftDiagnostics
import SwiftSyntax
import SwiftSyntaxBuilder
import SwiftSyntaxMacros

/// Stored `var` members that @Model persists.
private func persistedBinding(_ member: some DeclSyntaxProtocol, unmarked: Bool = false) -> (VariableDeclSyntax, PatternBindingSyntax, String)? {
    guard let v = member.as(VariableDeclSyntax.self), v.bindingSpecifier.tokenKind == .keyword(.var),
          !v.modifiers.has(.static), !v.modifiers.has(.class),
          v.attributes.attribute(named: "Transient") == nil,
          !unmarked || (v.attributes.attribute(named: "_PersistedProperty") == nil
                        && v.attributes.attribute(named: "_TransformablePersistedProperty") == nil),
          v.bindings.count == 1, let b = v.bindings.first,
          b.accessorBlock == nil, let id = b.pattern.as(IdentifierPatternSyntax.self)
    else { return nil }
    return (v, b, id.identifier.text)
}

public struct PersistentModelMacro: MemberMacro, MemberAttributeMacro, ExtensionMacro {
    public static func expansion(
        of node: AttributeSyntax, providingMembersOf declaration: some DeclGroupSyntax,
        conformingTo protocols: [TypeSyntax], in context: some MacroExpansionContext
    ) throws -> [DeclSyntax] {
        guard let cls = declaration.as(ClassDeclSyntax.self) else {
            throw macroError("'@Model' can only be applied to a class", at: node)
        }
        let t = cls.name.text
        let acc = accessPrefix(of: cls.modifiers)
        var meta: [String] = []
        for member in declaration.memberBlock.members {
            if let (v, b, name) = persistedBinding(member.decl) {
                let dflt = b.initializer.map { $0.value.trimmedDescription } ?? "nil"
                var md = "nil"
                if let a = v.attributes.attribute(named: "Attribute") {
                    md = "SwiftData.Schema.Attribute(\(argText(a)))"
                } else if let r = v.attributes.attribute(named: "Relationship") {
                    md = "SwiftData.Schema.Relationship(\(argText(r)))"
                }
                meta.append("SwiftData.Schema.PropertyMetadata(name: \"\(name)\", keypath: \\\(t).\(name), defaultValue: \(dflt), metadata: \(md))")
            } else if let e = member.decl.as(MacroExpansionDeclSyntax.self),
                      ["Index", "Unique"].contains(e.macroName.text) {
                // #Index/#Unique expand to nothing; the model records them here.
                let generic = e.genericArgumentClause?.arguments.first?.argument.trimmedDescription ?? t
                let args = e.arguments.map { $0.text }.joined(separator: ", ")
                meta.append("SwiftData.Schema.PropertyMetadata(name: \"#\(e.macroName.text)\", keypath: \\\(t).self, defaultValue: nil, metadata: SwiftData.Schema.\(e.macroName.text)<\(generic)>(\(args)))")
            }
        }
        let list = meta.isEmpty ? "[]" : "[\n            " + meta.joined(separator: ",\n            ") + "\n        ]"
        return [
            """
            @Transient
            private var _$backingData: any SwiftData.BackingData<\(raw: t)> = \(raw: t).createBackingData()
            """,
            """
            \(raw: acc)var persistentBackingData: any SwiftData.BackingData<\(raw: t)> {
                get { _$backingData }
                set { _$backingData = newValue }
            }
            """,
            """
            \(raw: acc)static var schemaMetadata: [SwiftData.Schema.PropertyMetadata] {
                return \(raw: list)
            }
            """,
            """
            \(raw: acc)init(backingData: any SwiftData.BackingData<\(raw: t)>) {
                self.persistentBackingData = backingData
            }
            """,
            """
            @Transient
            private let _$observationRegistrar = Observation.ObservationRegistrar()
            """,
            """
            internal nonisolated func access<_M>(keyPath: KeyPath<\(raw: t), _M>) {
                _$observationRegistrar.access(self, keyPath: keyPath)
            }
            """,
            """
            internal nonisolated func withMutation<_M, _MR>(keyPath: KeyPath<\(raw: t), _M>, _ mutation: () throws -> _MR) rethrows -> _MR {
                try _$observationRegistrar.withMutation(of: self, keyPath: keyPath, mutation)
            }
            """,
            "struct _SwiftDataNoType {}",
        ]
    }

    public static func expansion(
        of node: AttributeSyntax, attachedTo declaration: some DeclGroupSyntax,
        providingAttributesFor member: some DeclSyntaxProtocol, in context: some MacroExpansionContext
    ) throws -> [AttributeSyntax] {
        guard let (v, _, _) = persistedBinding(member, unmarked: true) else { return [] }
        if v.attributes.attribute(named: "Attribute").map({ argText($0).contains(".transformable") }) == true {
            return ["@_TransformablePersistedProperty"]
        }
        return ["@_PersistedProperty"]
    }

    public static func expansion(
        of node: AttributeSyntax, attachedTo declaration: some DeclGroupSyntax,
        providingExtensionsOf type: some TypeSyntaxProtocol, conformingTo protocols: [TypeSyntax],
        in context: some MacroExpansionContext
    ) throws -> [ExtensionDeclSyntax] {
        guard declaration.is(ClassDeclSyntax.self) else { return [] }
        var out: [ExtensionDeclSyntax] = []
        for (name, text) in [("PersistentModel", "SwiftData.PersistentModel"), ("Observable", "Observation.Observable"),
                             ("Sendable", "@unchecked Sendable")] {
            if protocols.contains(where: { $0.trimmedDescription.hasSuffix(name) }) {
                out.append(try ExtensionDeclSyntax("extension \(type.trimmed): \(raw: text) {}"))
            }
        }
        return out
    }
}

func argText(_ attr: AttributeSyntax) -> String {
    guard case .argumentList(let args) = attr.arguments else { return "" }
    return args.map { $0.text }.joined(separator: ", ")
}

// MARK: - property macros

public struct PersistedPropertyMacro: AccessorMacro, PeerMacro {
    static func target(_ declaration: some DeclSyntaxProtocol, _ node: AttributeSyntax) throws -> (String, PatternBindingSyntax) {
        guard let v = declaration.as(VariableDeclSyntax.self), v.bindings.count == 1, let b = v.bindings.first,
              let id = b.pattern.as(IdentifierPatternSyntax.self), b.accessorBlock == nil
        else { throw macroError("'\(node.attributeName.trimmedDescription)' can only be applied to a stored 'var' property", at: node) }
        return (id.identifier.text, b)
    }

    public static func expansion(
        of node: AttributeSyntax, providingAccessorsOf declaration: some DeclSyntaxProtocol,
        in context: some MacroExpansionContext
    ) throws -> [AccessorDeclSyntax] {
        let (name, _) = try target(declaration, node)
        return [
            """
            @storageRestrictions(accesses: _$backingData, initializes: _\(raw: name))
            init(initialValue) {
                _$backingData.setValue(forKey: \\.\(raw: name), to: initialValue)
                _\(raw: name) = _SwiftDataNoType()
            }
            """,
            """
            get {
                access(keyPath: \\.\(raw: name))
                return self.getValue(forKey: \\.\(raw: name))
            }
            """,
            """
            set {
                withMutation(keyPath: \\.\(raw: name)) {
                    self.setValue(forKey: \\.\(raw: name), to: newValue)
                }
            }
            """,
        ]
    }

    public static func expansion(
        of node: AttributeSyntax, providingPeersOf declaration: some DeclSyntaxProtocol,
        in context: some MacroExpansionContext
    ) throws -> [DeclSyntax] {
        let (name, _) = try target(declaration, node)
        return ["@Transient\nprivate var _\(raw: name): _SwiftDataNoType = _SwiftDataNoType()"]
    }
}

/// GUESS: Apple's transformable path differs (value transformer round trip); this one stores through the same backing data.
public struct TransformablePersistedPropertyMacro: AccessorMacro, PeerMacro {
    public static func expansion(
        of node: AttributeSyntax, providingAccessorsOf declaration: some DeclSyntaxProtocol, in context: some MacroExpansionContext
    ) throws -> [AccessorDeclSyntax] {
        try PersistedPropertyMacro.expansion(of: node, providingAccessorsOf: declaration, in: context)
    }

    public static func expansion(
        of node: AttributeSyntax, providingPeersOf declaration: some DeclSyntaxProtocol, in context: some MacroExpansionContext
    ) throws -> [DeclSyntax] {
        try PersistedPropertyMacro.expansion(of: node, providingPeersOf: declaration, in: context)
    }
}

private func requireStoredVar(_ declaration: some DeclSyntaxProtocol, _ node: AttributeSyntax) throws {
    guard let v = declaration.as(VariableDeclSyntax.self), v.bindingSpecifier.tokenKind == .keyword(.var),
          v.bindings.allSatisfy({ $0.accessorBlock == nil }), !v.modifiers.has(.static)
    else { throw macroError("'@\(node.attributeName.trimmedDescription)' can only be applied to a stored 'var' property", at: node) }
}

public struct AttributePropertyMacro: PeerMacro {
    public static func expansion(
        of node: AttributeSyntax, providingPeersOf declaration: some DeclSyntaxProtocol, in context: some MacroExpansionContext
    ) throws -> [DeclSyntax] {
        try requireStoredVar(declaration, node)
        if declaration.as(VariableDeclSyntax.self)!.attributes.attribute(named: "Transient") != nil {
            throw macroError("'@Attribute' cannot be combined with '@Transient'", at: node)
        }
        return []
    }
}

public struct RelationshipPropertyMacro: PeerMacro {
    public static func expansion(
        of node: AttributeSyntax, providingPeersOf declaration: some DeclSyntaxProtocol, in context: some MacroExpansionContext
    ) throws -> [DeclSyntax] {
        try requireStoredVar(declaration, node)
        return []
    }
}

public struct TransientPropertyMacro: PeerMacro {
    public static func expansion(
        of node: AttributeSyntax, providingPeersOf declaration: some DeclSyntaxProtocol, in context: some MacroExpansionContext
    ) throws -> [DeclSyntax] {
        // Also used on the macro's own generated storage, so keep it permissive.
        guard declaration.is(VariableDeclSyntax.self) else {
            throw macroError("'@Transient' can only be applied to a property", at: node)
        }
        return []
    }
}

// MARK: - freestanding

public struct IndexMacro: DeclarationMacro {
    public static func expansion(
        of node: some FreestandingMacroExpansionSyntax, in context: some MacroExpansionContext
    ) throws -> [DeclSyntax] {
        if node.arguments.isEmpty { throw macroError("'#Index' requires at least one index", at: node) }
        return []
    }
}

public struct UniqueConstraintsMacro: DeclarationMacro {
    public static func expansion(
        of node: some FreestandingMacroExpansionSyntax, in context: some MacroExpansionContext
    ) throws -> [DeclSyntax] {
        if node.arguments.isEmpty { throw macroError("'#Unique' requires at least one constraint", at: node) }
        return []
    }
}

// MARK: - ModelActor

public struct PersistentModelActorMacro: MemberMacro, ExtensionMacro {
    public static func expansion(
        of node: AttributeSyntax, providingMembersOf declaration: some DeclGroupSyntax,
        conformingTo protocols: [TypeSyntax], in context: some MacroExpansionContext
    ) throws -> [DeclSyntax] {
        guard let a = declaration.as(ActorDeclSyntax.self) else {
            throw macroError("'@ModelActor' can only be applied to an actor", at: node)
        }
        let acc = accessPrefix(of: a.modifiers)
        return [
            "\(raw: acc)nonisolated let modelExecutor: any SwiftData.ModelExecutor",
            "\(raw: acc)nonisolated let modelContainer: SwiftData.ModelContainer",
            """
            \(raw: acc)init(modelContainer: SwiftData.ModelContainer) {
                let modelContext = ModelContext(modelContainer)
                self.modelExecutor = SwiftData.DefaultSerialModelExecutor(modelContext: modelContext)
                self.modelContainer = modelContainer
            }
            """,
        ]
    }

    public static func expansion(
        of node: AttributeSyntax, attachedTo declaration: some DeclGroupSyntax,
        providingExtensionsOf type: some TypeSyntaxProtocol, conformingTo protocols: [TypeSyntax],
        in context: some MacroExpansionContext
    ) throws -> [ExtensionDeclSyntax] {
        guard declaration.is(ActorDeclSyntax.self) else { return [] }
        return [try ExtensionDeclSyntax("extension \(type.trimmed): SwiftData.ModelActor {}")]
    }
}

// MARK: - @Query

public struct QueryMacro: AccessorMacro, PeerMacro {
    static func parts(_ declaration: some DeclSyntaxProtocol, _ node: AttributeSyntax) throws -> (String, TypeSyntax) {
        guard let v = declaration.as(VariableDeclSyntax.self), v.bindings.count == 1, let b = v.bindings.first,
              let id = b.pattern.as(IdentifierPatternSyntax.self), let ty = b.typeAnnotation?.type
        else { throw macroError("'@Query' requires a single property with an explicit type annotation", at: node) }
        return (id.identifier.text, ty)
    }

    public static func expansion(
        of node: AttributeSyntax, providingAccessorsOf declaration: some DeclSyntaxProtocol, in context: some MacroExpansionContext
    ) throws -> [AccessorDeclSyntax] {
        let (name, _) = try parts(declaration, node)
        return ["get { _\(raw: name).wrappedValue }"]
    }

    public static func expansion(
        of node: AttributeSyntax, providingPeersOf declaration: some DeclSyntaxProtocol, in context: some MacroExpansionContext
    ) throws -> [DeclSyntax] {
        let (name, ty) = try parts(declaration, node)
        guard let arr = ty.as(ArrayTypeSyntax.self) else {
            throw macroError("'@Query' currently supports properties of type [Model]", at: ty)
        }
        let element = arr.element.trimmedDescription
        var args: [String] = []
        var order = ".forward"
        let labeled: [LabeledExprSyntax]
        if case .argumentList(let l) = node.arguments { labeled = Array(l) } else { labeled = [] }
        if let o = labeled.first(where: { $0.label?.text == "order" }) { order = o.expression.trimmedDescription }
        for a in labeled where a.label?.text != "order" {
            if a.label?.text == "sort", a.expression.is(KeyPathExprSyntax.self) {
                args.append("sort: [SortDescriptor(\(a.expression.trimmedDescription), order: \(order))]")
            } else {
                args.append(a.text)
            }
        }
        return ["private var _\(raw: name) = SwiftData.Query<\(raw: element), \(raw: arr.trimmedDescription)>(\(raw: args.joined(separator: ", ")))"]
    }
}
