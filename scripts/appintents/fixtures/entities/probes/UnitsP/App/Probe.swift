import AppIntents
import Foundation

// INIX-463: @Parameter of the six units whose resolvableInputTypes were never probed (UnitMass was, in 5.INIX-423), plain and optional.
public struct UnitParamsIntent: AppIntent {
    public static let title: LocalizedStringResource = "UnitParams"
    @Parameter(title: "Length") public var length: Measurement<UnitLength>
    @Parameter(title: "Temperature") public var temperature: Measurement<UnitTemperature>
    @Parameter(title: "Volume") public var volume: Measurement<UnitVolume>
    @Parameter(title: "Speed") public var speed: Measurement<UnitSpeed>
    @Parameter(title: "Energy") public var energy: Measurement<UnitEnergy>
    @Parameter(title: "Duration") public var duration: Measurement<UnitDuration>
    @Parameter(title: "Mass") public var mass: Measurement<UnitMass>
    @Parameter(title: "OptLength") public var optLength: Measurement<UnitLength>?
    @Parameter(title: "OptDuration") public var optDuration: Measurement<UnitDuration>?
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}
