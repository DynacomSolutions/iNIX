import AppIntents
import Foundation

// INIX-463 (iOS 17 rejects it: init(title:) needs iOS 26.0): a custom Dimension subclass as @Property and @Parameter.
public final class UnitBeauty: Dimension, @unchecked Sendable {
    public static let beans = UnitBeauty(symbol: "b", converter: UnitConverterLinear(coefficient: 1))
    public override class func baseUnit() -> UnitBeauty { beans }
}

@available(iOS 26.0, *)
public struct BeautyEntity: AppEntity {
    public static let typeDisplayRepresentation: TypeDisplayRepresentation = "Beauty"
    public static let defaultQuery = BeautyQuery()
    public var id: String
    @Property(title: "Beauty") public var beauty: Measurement<UnitBeauty>
    public var displayRepresentation: DisplayRepresentation { DisplayRepresentation(title: "\(id)") }
}

@available(iOS 26.0, *)
public struct BeautyQuery: EntityQuery {
    public init() {}
    public func entities(for identifiers: [String]) async throws -> [BeautyEntity] { [] }
}

@available(iOS 26.0, *)
public struct BeautyIntent: AppIntent {
    public static let title: LocalizedStringResource = "Beauty"
    @Parameter(title: "Beauty") public var beauty: Measurement<UnitBeauty>
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}
