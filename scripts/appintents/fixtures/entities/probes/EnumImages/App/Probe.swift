import AppIntents

// INIX-251: DisplayRepresentation images on enum cases (SF Symbol, named asset, template flag, with subtitle and synonyms).
public enum Shape: String, AppEnum {
    case circle, square, triangle, star, round, plain
    public static let typeDisplayRepresentation: TypeDisplayRepresentation = "Shape"
    public static let caseDisplayRepresentations: [Shape: DisplayRepresentation] = [
        .circle: DisplayRepresentation(title: "Circle", image: .init(systemName: "circle")),
        .square: DisplayRepresentation(title: "Square", subtitle: "Four sides", image: .init(systemName: "square", isTemplate: true)),
        .triangle: DisplayRepresentation(title: "Triangle", image: .init(named: "triangle-asset")),
        .star: DisplayRepresentation(title: "Star", image: .init(named: "star-asset", isTemplate: false), synonyms: ["spark"]),
        .round: DisplayRepresentation(title: "Round", image: .init(named: "round-asset", displayStyle: .circular)),
        .plain: DisplayRepresentation(title: "Plain")]
}

public struct ShapeIntent: AppIntent {
    public static let title: LocalizedStringResource = "Shape"
    @Parameter(title: "Shape") public var shape: Shape
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}
