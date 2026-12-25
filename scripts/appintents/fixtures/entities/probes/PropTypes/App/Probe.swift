import AppIntents
import Foundation

// INIX-423: @Property of IntentPerson, IntentCurrencyAmount and Measurement units other than UnitLength.
public struct ValueEntity: AppEntity {
    public static let typeDisplayRepresentation: TypeDisplayRepresentation = "Value"
    public static let defaultQuery = ValueQuery()
    public var id: String
    @Property(title: "Person") public var person: IntentPerson
    @Property(title: "Maybe person") public var maybePerson: IntentPerson?
    @Property(title: "Price") public var price: IntentCurrencyAmount
    @Property(title: "Maybe price") public var maybePrice: IntentCurrencyAmount?
    @Property(title: "Mass") public var mass: Measurement<UnitMass>
    @Property(title: "Temperature") public var temperature: Measurement<UnitTemperature>
    @Property(title: "Duration") public var duration: Measurement<UnitDuration>
    @Property(title: "Speed") public var speed: Measurement<UnitSpeed>
    @Property(title: "Volume") public var volume: Measurement<UnitVolume>
    @Property(title: "Energy") public var energy: Measurement<UnitEnergy>
    @Property(title: "Maybe mass") public var maybeMass: Measurement<UnitMass>?
    public var displayRepresentation: DisplayRepresentation { DisplayRepresentation(title: "\(id)") }
}

public struct ValueQuery: EntityQuery {
    public init() {}
    public func entities(for identifiers: [String]) async throws -> [ValueEntity] { [] }
}

public struct ValueIntent: AppIntent {
    public static let title: LocalizedStringResource = "Value"
    @Parameter(title: "Value") public var value: ValueEntity
    @Parameter(title: "Person") public var person: IntentPerson
    @Parameter(title: "Price") public var price: IntentCurrencyAmount
    @Parameter(title: "Mass") public var mass: Measurement<UnitMass>
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}
