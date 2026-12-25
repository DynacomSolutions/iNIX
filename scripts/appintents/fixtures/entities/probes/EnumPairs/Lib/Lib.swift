import AppIntents

public enum PairKind: String, AppEnum {
    case one, two, three, four
    case five = "raw-five", six = "raw-six"
    case seven = "eight", eight = "seven"
    case nine, ten = "raw-ten"
    public static let typeDisplayRepresentation: TypeDisplayRepresentation = "Pair Kind"
    public static let caseDisplayRepresentations: [PairKind: DisplayRepresentation] = [
        .one: "Alpha", .two: "Alpha", .three: "Beta", .four: "Beta", .five: "Gamma", .six: "Gamma", .seven: "Delta", .eight: "Delta", .nine: "Eps", .ten: "Eps"]
}
public enum TripleKind: String, AppEnum {
    case a, b, c
    case d = "raw-d", e = "raw-e"
    public static let typeDisplayRepresentation: TypeDisplayRepresentation = "Triple Kind"
    public static let caseDisplayRepresentations: [TripleKind: DisplayRepresentation] = [.a: "Same", .b: "Same", .c: "Same", .d: "Other", .e: "Other"]
}
public struct LibPackage: AppIntentsPackage {}
public struct LibIntent: AppIntent {
    public static let title: LocalizedStringResource = "Lib intent"
    @Parameter(title: "Kind") public var kind: PairKind
    @Parameter(title: "Triple") public var triple: TripleKind
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}
