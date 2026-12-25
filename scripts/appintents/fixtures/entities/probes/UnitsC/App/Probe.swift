import AppIntents
import Foundation

// INIX-457: @Property and @Parameter of Measurement units other than the seven of INIX-251/423.
public struct UnitEntity: AppEntity {
    public static let typeDisplayRepresentation: TypeDisplayRepresentation = "Unit"
    public static let defaultQuery = UnitQuery()
    public var id: String
    @Property(title: "UnitIlluminance") public var illuminance: Measurement<UnitIlluminance>
    @Property(title: "UnitFuelEfficiency") public var fuelEfficiency: Measurement<UnitFuelEfficiency>
    @Property(title: "UnitConcentrationMass") public var concentrationMass: Measurement<UnitConcentrationMass>
    @Property(title: "UnitDispersion") public var dispersion: Measurement<UnitDispersion>
    @Property(title: "UnitInformationStorage") public var informationStorage: Measurement<UnitInformationStorage>
    public var displayRepresentation: DisplayRepresentation { DisplayRepresentation(title: "\(id)") }
}

public struct UnitQuery: EntityQuery {
    public init() {}
    public func entities(for identifiers: [String]) async throws -> [UnitEntity] { [] }
}

public struct UnitIntent: AppIntent {
    public static let title: LocalizedStringResource = "Unit"
    @Parameter(title: "Unit") public var unit: UnitEntity
    @Parameter(title: "UnitIlluminance") public var pilluminance: Measurement<UnitIlluminance>
    @Parameter(title: "UnitFuelEfficiency") public var pfuelEfficiency: Measurement<UnitFuelEfficiency>
    @Parameter(title: "UnitConcentrationMass") public var pconcentrationMass: Measurement<UnitConcentrationMass>
    @Parameter(title: "UnitDispersion") public var pdispersion: Measurement<UnitDispersion>
    @Parameter(title: "UnitInformationStorage") public var pinformationStorage: Measurement<UnitInformationStorage>
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}
