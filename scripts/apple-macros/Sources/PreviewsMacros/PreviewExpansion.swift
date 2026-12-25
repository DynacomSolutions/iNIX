import Foundation
import SwiftDiagnostics
import SwiftSyntax
import SwiftSyntaxBuilder
import SwiftSyntaxMacros

/// The `PreviewRegistry` type that every `#Preview` macro of `PreviewsMacros` writes (3.INIX-556 KitViewMacro, 3.INIX-572 SwiftUIView and
/// SwiftUIViewGroup_1). Only the code inside the `DeveloperToolsSupport.Preview { ... }` closure depends on the macro: `wrap` gets the body
/// closure and returns that code at column 0, and it is placed at the indentation Apple's text has (12 spaces). The body closure is either the
/// trailing closure or the labelled `body:` argument; with the labelled form Apple keeps the argument list and replaces the `body:` closure by
/// the wrapped one. When `wrap` returns nil (SwiftUIViewGroup_1), the body closure is passed as written, its lines after the first moved right
/// by the 8 columns of the `DeveloperToolsSupport.Preview` call.
enum PreviewExpansion {
    struct Body {
        /// The body closure as written, without its outer trivia.
        let closure: ClosureExprSyntax
        /// True for `#Preview(..., body: { ... })`.
        let labelled: Bool
        /// The closure's text; each line after the first keeps its source indentation.
        var text: String { closure.with(\.leadingTrivia, []).with(\.trailingTrivia, []).description }
    }

    static var xcode26: Bool { ProcessInfo.processInfo.environment["INIX_PREVIEWS_MACROS_XCODE"] == "26" }

    static func expand(_ node: some FreestandingMacroExpansionSyntax, in context: some MacroExpansionContext, macro: String,
                       wrap: (Body) throws -> String?) throws -> [DeclSyntax] {
        let refuse = { (why: String) in DiagnosticsError(diagnostics: [Diagnostic(node: Syntax(node), message: PreviewMessage("PreviewsMacros.\(macro) (Linux plugin, 3.INIX-572): \(why)"))]) }
        let labelledBody = node.arguments.last.flatMap { $0.label?.text == "body" ? $0 : nil }
        let body: Body
        if let trailing = node.trailingClosure {
            guard node.additionalTrailingClosures.isEmpty, labelledBody == nil else { throw refuse("a body closure and further closures together are not supported") }
            body = Body(closure: trailing, labelled: false)
        } else if let arg = labelledBody, let closure = arg.expression.as(ClosureExprSyntax.self) {
            body = Body(closure: closure, labelled: true)
        } else {
            throw refuse("the body must be a closure, as a trailing closure or as the labelled body: argument")
        }
        // The location of the `#`, after any attribute (`@available(iOS 17, *) #Preview` gives the line of `#Preview`, as Apple's does).
        guard let loc = context.location(of: node.pound, at: .afterLeadingTrivia, filePathMode: .fileID) else {
            throw refuse("#Preview has no source location")
        }
        let name = context.makeUniqueName("PreviewRegistry")
        let structKeyword = xcode26 ? "struct" : "nonisolated struct", makeAttr = xcode26 ? "" : "@MainActor "
        // nil: the body closure as written (SwiftUIViewGroup_1), its lines after the first at the indentation of the call (8 columns).
        let closure = try wrap(body).map { "{\n" + indent($0, 12) + "\n        }" } ?? indentAfterFirst(body.text, 8)
        var call: String
        if body.labelled {
            // The argument list as written, with the body: closure replaced by the wrapped code.
            let args = node.arguments.dropLast().map { $0.trimmedDescription }.joined(separator: " ")
            call = "DeveloperToolsSupport.Preview(" + (args.isEmpty ? "" : args + " ") + "body: " + closure + ")"
        } else {
            let preview = "DeveloperToolsSupport.Preview" + (node.arguments.isEmpty ? "" : "(" + node.arguments.trimmedDescription + ")")
            call = preview + " " + closure
        }
        let (condition, copied) = try availability(of: node, refuse: refuse)
        if let spec = condition {
            // Apple's text for `@available` above the registry type's floor: the call one level in, under `if #available`.
            let lines = call.split(separator: "\n", omittingEmptySubsequences: false)
            call = "if #available(\(spec)) {\n            " + lines[0] + lines.dropFirst().map { "\n" + ($0.isEmpty ? "" : "    " + $0) }.joined()
                + "\n        } else {\n            throw DeveloperToolsSupport.PreviewUnavailable()\n        }"
        }
        return ["""
            @available(iOS 17.0, macOS 14.0, tvOS 17.0, visionOS 1.0, watchOS 10.0, *)\(raw: copied.map { "\n" + $0 }.joined())
            \(raw: structKeyword) \(name): DeveloperToolsSupport.PreviewRegistry {
                static var fileID: String {
                    \(loc.file)
                }
                static var line: Int {
                    \(loc.line)
                }
                static var column: Int {
                    \(loc.column)
                }

                \(raw: makeAttr)static func makePreview() throws -> DeveloperToolsSupport.Preview {
                    \(raw: call)
                }
            }
            """]
    }

    /// The registry type's floor, which Apple writes as its `@available`.
    static let floor: [String: [Int]] = ["iOS": [17, 0], "macOS": [14, 0], "tvOS": [17, 0], "visionOS": [1, 0], "watchOS": [10, 0]]
    /// Platforms with no floor that Apple keeps in the condition as written (measured: macCatalyst, iOSApplicationExtension).
    static let otherPlatforms: Set<String> = ["macCatalyst", "iOSApplicationExtension", "macOSApplicationExtension", "tvOSApplicationExtension",
                                               "watchOSApplicationExtension", "visionOSApplicationExtension", "macCatalystApplicationExtension"]

    /// The `if #available` condition of Apple's text for the `@available` attributes before the macro, or nil for none, and the attributes
    /// Apple repeats on the registry type. Measured with Xcode 26.0 and 27.0 (`examples/previews-kit/Availability.swift`,
    /// `AvailabilityMore.swift`, `ArgumentsAvailability.swift`):
    /// - the platform versions of every `@available` attribute are merged, sorted by platform name and followed by `*`;
    /// - a version is written with at least a minor component (`18` gives `18.0`, `18.2.1` stays);
    /// - `@available(iOS, introduced: 18.0)` counts as `iOS 18.0`; with one platform in two attributes the higher version is kept;
    /// - a version at the registry type's floor or below is left out; with none left there is no condition;
    /// - macCatalyst and the application-extension platforms have no floor and are kept;
    /// - an attribute that starts with `*` (`@available(*, deprecated)`) adds no condition; Apple repeats it, as written, after the type's own
    ///   `@available`.
    /// Shapes whose text was not captured are refused: any other platform, and labelled arguments other than `introduced:` after a platform.
    static func availability(of node: some FreestandingMacroExpansionSyntax, refuse: (String) -> Error) throws -> (condition: String?, copied: [String]) {
        guard let decl = node.as(MacroExpansionDeclSyntax.self) else { return (nil, []) }
        var versions: [String: [Int]] = [:], copied: [String] = []
        func add(_ platform: String, _ v: VersionTupleSyntax?) throws {
            guard floor[platform] != nil || otherPlatforms.contains(platform) else {
                throw refuse("@available(\(platform) ...) before #Preview is not supported")
            }
            guard let v, let major = Int(v.major.text) else { return }
            var parts = [major] + v.components.compactMap { Int($0.number.text) }
            if parts.count == 1 { parts.append(0) }
            if let old = versions[platform], !old.lexicographicallyPrecedes(parts) { return }
            versions[platform] = parts
        }
        for case let .attribute(attr) in decl.attributes where attr.attributeName.trimmedDescription == "available" {
            guard case let .availability(args)? = attr.arguments else { continue }
            if case .token(let t)? = args.first?.argument, t.text == "*" {
                copied.append(attr.trimmedDescription)
                continue
            }
            if case .token(let platform)? = args.first?.argument {
                // `@available(iOS, introduced: 18.0)`: only `introduced:` was captured.
                for arg in args.dropFirst() {
                    guard case .availabilityLabeledArgument(let l) = arg.argument, l.label.text == "introduced", case .version(let v) = l.value else {
                        throw refuse("@available(\(platform.text), \(arg.argument.trimmedDescription)) before #Preview is not supported")
                    }
                    try add(platform.text, v)
                }
                continue
            }
            for arg in args {
                switch arg.argument {
                case .token:
                    continue  // `*`
                case .availabilityLabeledArgument(let l):
                    throw refuse("@available(..., \(l.label.text): ...) before #Preview is not supported")
                case .availabilityVersionRestriction(let p):
                    try add(p.platform.text, p.version)
                }
            }
        }
        let kept = versions.filter { k, v in floor[k].map { $0.lexicographicallyPrecedes(v) } ?? true }
            .sorted { $0.key.lowercased() < $1.key.lowercased() }
        let condition = kept.map { "\($0.key) " + $0.value.map(String.init).joined(separator: ".") }.joined(separator: ", ")
        return (kept.isEmpty ? nil : condition + ", *", copied)
    }

    /// The lines of `text` after the first move right by `n` spaces (empty lines stay empty).
    static func indentAfterFirst(_ text: String, _ n: Int) -> String {
        let lines = text.split(separator: "\n", omittingEmptySubsequences: false)
        return ([String(lines[0])] + lines.dropFirst().map { $0.isEmpty ? "" : String(repeating: " ", count: n) + $0 }).joined(separator: "\n")
    }

    /// Every line of `text` moves right by `n` spaces (empty lines stay empty).
    static func indent(_ text: String, _ n: Int) -> String {
        let pad = String(repeating: " ", count: n)
        return text.split(separator: "\n", omittingEmptySubsequences: false).map { $0.isEmpty ? "" : pad + $0 }.joined(separator: "\n")
    }
}
