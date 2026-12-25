import AppIntents
import Foundation

// INIX-457: @Property and @Parameter of Measurement units other than the seven of INIX-251/423.
public struct UnitEntity: AppEntity {
    public static let typeDisplayRepresentation: TypeDisplayRepresentation = "Unit"
    public static let defaultQuery = UnitQuery()
    public var id: String
    @Property(title: "UnitAngle") public var angle: Measurement<UnitAngle>
    @Property(title: "UnitPressure") public var pressure: Measurement<UnitPressure>
    @Property(title: "UnitArea") public var area: Measurement<UnitArea>
    @Property(title: "UnitFrequency") public var frequency: Measurement<UnitFrequency>
    @Property(title: "UnitPower") public var power: Measurement<UnitPower>
    public var displayRepresentation: DisplayRepresentation { DisplayRepresentation(title: "\(id)") }
}

public struct UnitQuery: EntityQuery {
    public init() {}
    public func entities(for identifiers: [String]) async throws -> [UnitEntity] { [] }
}

public struct UnitIntent: AppIntent {
    public static let title: LocalizedStringResource = "Unit"
    @Parameter(title: "Unit") public var unit: UnitEntity
    @Parameter(title: "UnitAngle") public var pangle: Measurement<UnitAngle>
    @Parameter(title: "UnitPressure") public var ppressure: Measurement<UnitPressure>
    @Parameter(title: "UnitArea") public var parea: Measurement<UnitArea>
    @Parameter(title: "UnitFrequency") public var pfrequency: Measurement<UnitFrequency>
    @Parameter(title: "UnitPower") public var ppower: Measurement<UnitPower>
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}
