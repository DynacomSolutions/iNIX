import AppIntentsMacros
import FoundationMacros
import PreviewsMacros
import SwiftCompilerPlugin
import SwiftDataMacros
import SwiftSyntaxMacros
import TipKitMacros

// Each type is listed once; the compiler selects it by "<module>.<type>" from
// #externalMacro(module:type:) in the Apple SDK interfaces.
@main
struct AppleMacrosPlugin: CompilerPlugin {
    var providingMacros: [Macro.Type] = [
        // FoundationMacros (patched build: Foundation-qualified names)
        FoundationMacros.PredicateMacro.self,
        FoundationMacros.ExpressionMacro.self,
        FoundationMacros.BundleMacro.self,
        // SwiftDataMacros
        PersistentModelMacro.self,
        PersistentModelActorMacro.self,
        PersistedPropertyMacro.self,
        TransformablePersistedPropertyMacro.self,
        AttributePropertyMacro.self,
        RelationshipPropertyMacro.self,
        TransientPropertyMacro.self,
        IndexMacro.self,
        UniqueConstraintsMacro.self,
        QueryMacro.self,
        // TipKitMacros
        ParameterMacro.self,
        RuleMacro.self,
        // AppIntentsMacros
        EntityPropertyMacro.self,
        _UnionValueMacro.self,
        AppIntentMacro.self,
        AppEntityMacro.self,
        AppEnumMacro.self,
        AssistantIntentMacros.self,
        AssistantEntityMacros.self,
        AssistantEnumMacros.self,
        ModelDelegationIntentMacro.self,
        // PreviewsMacros: the UIKit/AppKit #Preview (3.INIX-556) and the SwiftUI #Preview and #Preview(arguments:) (3.INIX-572)
        KitViewMacro.self,
        SwiftUIView.self,
        SwiftUIViewGroup_1.self,
    ]
}
