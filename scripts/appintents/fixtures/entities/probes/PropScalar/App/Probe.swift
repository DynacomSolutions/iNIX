import AppIntents
import Foundation

// INIX-251: @Property of every scalar type, optional and not.
public struct ScalarEntity: AppEntity {
    public static let typeDisplayRepresentation: TypeDisplayRepresentation = "Scalar"
    public static let defaultQuery = ScalarQuery()
    public var id: String
    @Property(title: "Name") public var name: String
    @Property(title: "Count") public var count: Int
    @Property(title: "Weight") public var weight: Double
    @Property(title: "Done") public var done: Bool
    @Property(title: "Due") public var due: Date
    @Property(title: "Link") public var link: URL
    @Property(title: "Note") public var note: String?
    @Property(title: "Rank") public var rank: Int?
    @Property(title: "Ratio") public var ratio: Double?
    @Property(title: "Flag") public var flag: Bool?
    @Property(title: "Moment") public var moment: Date?
    @Property(title: "Site") public var site: URL?
    public var displayRepresentation: DisplayRepresentation { DisplayRepresentation(title: "\(id)") }
}

public struct ScalarQuery: EntityQuery {
    public init() {}
    public func entities(for identifiers: [String]) async throws -> [ScalarEntity] { [] }
}

public struct ScalarIntent: AppIntent {
    public static let title: LocalizedStringResource = "Scalar"
    @Parameter(title: "Scalar") public var scalar: ScalarEntity
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}
