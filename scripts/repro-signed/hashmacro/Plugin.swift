// 2.INIX-395: host macro plugin whose expansion follows Dictionary iteration order, which SWIFT_DETERMINISTIC_HASHING cannot fix because swift-frontend starts plugins with an empty environment (the expansion prints the variable it sees).
import Glibc
import SwiftCompilerPlugin
import SwiftSyntax
import SwiftSyntaxMacros

public struct DictOrder: ExpressionMacro {
    public static func expansion(of node: some FreestandingMacroExpansionSyntax, in context: some MacroExpansionContext) throws -> ExprSyntax {
        let d: [String: Int] = ["alpha": 1, "bravo": 2, "charlie": 3, "delta": 4, "echo": 5, "foxtrot": 6, "golf": 7, "hotel": 8, "india": 9, "juliet": 10]
        let s = d.keys.joined(separator: ",") + (getenv("SWIFT_DETERMINISTIC_HASHING").map { ";env=" + String(cString: $0) } ?? ";env unset")   // Dictionary order is seeded per process
        return "\"\(raw: s)\""
    }
}

// 2.INIX-412: the same with a Set.
public struct SetOrder: ExpressionMacro {
    public static func expansion(of node: some FreestandingMacroExpansionSyntax, in context: some MacroExpansionContext) throws -> ExprSyntax {
        let s = Set(["alpha", "bravo", "charlie", "delta", "echo", "foxtrot", "golf", "hotel", "india", "juliet"]).joined(separator: ",")
        return "\"\(raw: s)\""
    }
}

@main struct DictMacros: CompilerPlugin { let providingMacros: [Macro.Type] = [DictOrder.self, SetOrder.self] }
