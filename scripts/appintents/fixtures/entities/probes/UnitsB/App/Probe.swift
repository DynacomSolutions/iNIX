import AppIntents
import Foundation

// INIX-457: @Property and @Parameter of Measurement units other than the seven of INIX-251/423.
public struct UnitEntity: AppEntity {
    public static let typeDisplayRepresentation: TypeDisplayRepresentation = "Unit"
    public static let defaultQuery = UnitQuery()
    public var id: String
    @Property(title: "UnitElectricCharge") public var electricCharge: Measurement<UnitElectricCharge>
    @Property(title: "UnitElectricCurrent") public var electricCurrent: Measurement<UnitElectricCurrent>
    @Property(title: "UnitElectricPotentialDifference") public var electricPotentialDifference: Measurement<UnitElectricPotentialDifference>
    @Property(title: "UnitElectricResistance") public var electricResistance: Measurement<UnitElectricResistance>
    public var displayRepresentation: DisplayRepresentation { DisplayRepresentation(title: "\(id)") }
}

public struct UnitQuery: EntityQuery {
    public init() {}
    public func entities(for identifiers: [String]) async throws -> [UnitEntity] { [] }
}

public struct UnitIntent: AppIntent {
    public static let title: LocalizedStringResource = "Unit"
    @Parameter(title: "Unit") public var unit: UnitEntity
    @Parameter(title: "UnitElectricCharge") public var pelectricCharge: Measurement<UnitElectricCharge>
    @Parameter(title: "UnitElectricCurrent") public var pelectricCurrent: Measurement<UnitElectricCurrent>
    @Parameter(title: "UnitElectricPotentialDifference") public var pelectricPotentialDifference: Measurement<UnitElectricPotentialDifference>
    @Parameter(title: "UnitElectricResistance") public var pelectricResistance: Measurement<UnitElectricResistance>
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}
