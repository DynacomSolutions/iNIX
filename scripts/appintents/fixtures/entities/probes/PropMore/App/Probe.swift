import AppIntents
import Foundation

// INIX-251: @Property of the remaining value types the stand-in knows (DateComponents, AttributedString, Measurement, IntentFile).
public struct MoreEntity: AppEntity {
    public static let typeDisplayRepresentation: TypeDisplayRepresentation = "More"
    public static let defaultQuery = MoreQuery()
    public var id: String
    @Property(title: "Parts") public var parts: DateComponents
    @Property(title: "Rich") public var rich: AttributedString
    @Property(title: "Length") public var length: Measurement<UnitLength>
    @Property(title: "File") public var file: IntentFile
    @Property(title: "Dates") public var dates: [Date]
    @Property(title: "Maybe file") public var maybeFile: IntentFile?
    public var displayRepresentation: DisplayRepresentation { DisplayRepresentation(title: "\(id)") }
}

public struct MoreQuery: EntityQuery {
    public init() {}
    public func entities(for identifiers: [String]) async throws -> [MoreEntity] { [] }
}

public struct MoreIntent: AppIntent {
    public static let title: LocalizedStringResource = "More"
    @Parameter(title: "More") public var more: MoreEntity
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}
