import AppIntents

public enum RawKind: String, AppEnum {
    case alpha, beta = "raw-beta", gamma = "raw-gamma", delta = "Delta", epsilon = "beta"
    case sameA = "raw-same-a", sameB = "raw-same-b"
    public static let typeDisplayRepresentation: TypeDisplayRepresentation = "Raw Kind"
    public static let caseDisplayRepresentations: [RawKind: DisplayRepresentation] = [
        .alpha: "First", .beta: "Second", .gamma: "Third", .delta: "Fourth", .epsilon: "Fifth", .sameA: "Same", .sameB: "Same"]
}
public struct LibPackage: AppIntentsPackage {}
public struct LibIntent: AppIntent {
    public static let title: LocalizedStringResource = "Lib intent"
    @Parameter(title: "Kind") public var kind: RawKind
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}
