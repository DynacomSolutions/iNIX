import AppIntents
import EntLib

// INIX-423: defaults of a dependency enum with custom raw values in several cases, and cases that share a title.
public struct AppPackage: AppIntentsPackage {
    public static var includedPackages: [any AppIntentsPackage.Type] { [LibPackage.self] }
}
public struct DefaultsIntent: AppIntent {
    public static let title: LocalizedStringResource = "Defaults"
    @Parameter(title: "Alpha", default: .alpha) public var alpha: RawKind
    @Parameter(title: "Beta", default: .beta) public var beta: RawKind
    @Parameter(title: "Gamma", default: .gamma) public var gamma: RawKind
    @Parameter(title: "Delta", default: .delta) public var delta: RawKind
    @Parameter(title: "Epsilon", default: .epsilon) public var epsilon: RawKind
    @Parameter(title: "Same A", default: .sameA) public var sameA: RawKind
    @Parameter(title: "Same B", default: .sameB) public var sameB: RawKind
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}
