import AppIntents
import Foundation

// INIX-457: EntityPropertyQuery comparators on Measurement properties (several units, optional).
public struct SampleEntity: AppEntity {
    public static let typeDisplayRepresentation: TypeDisplayRepresentation = "Sample"
    public static let defaultQuery = SampleQuery()
    public var id: String
    @Property(title: "Mass") public var mass: Measurement<UnitMass>
    @Property(title: "Length") public var length: Measurement<UnitLength>
    @Property(title: "Duration") public var duration: Measurement<UnitDuration>
    @Property(title: "Maybe temperature") public var temperature: Measurement<UnitTemperature>?
    public var displayRepresentation: DisplayRepresentation { DisplayRepresentation(title: "\(id)") }
}

public struct SampleQuery: EntityPropertyQuery {
    public init() {}
    nonisolated(unsafe) public static let properties = QueryProperties {
        Property(\SampleEntity.$mass) {
            EqualToComparator { NSPredicate(format: "mass = %f", $0.value) }
            NotEqualToComparator { NSPredicate(format: "mass != %f", $0.value) }
            GreaterThanComparator { NSPredicate(format: "mass > %f", $0.value) }
            GreaterThanOrEqualToComparator { NSPredicate(format: "mass >= %f", $0.value) }
            LessThanComparator { NSPredicate(format: "mass < %f", $0.value) }
            LessThanOrEqualToComparator { NSPredicate(format: "mass <= %f", $0.value) }
            IsBetweenComparator { NSPredicate(format: "mass BETWEEN {%f, %f}", $0.value, $1.value) }
        }
        Property(\SampleEntity.$length) {
            LessThanComparator { NSPredicate(format: "length < %f", $0.value) }
        }
        Property(\SampleEntity.$duration) {
            IsBetweenComparator { NSPredicate(format: "duration BETWEEN {%f, %f}", $0.value, $1.value) }
        }
        Property(\SampleEntity.$temperature) {
            GreaterThanComparator { NSPredicate(format: "temperature > %f", $0.value) }
        }
    }
    nonisolated(unsafe) public static let sortingOptions = SortingOptions {
        SortableBy(\SampleEntity.$mass)
        SortableBy(\SampleEntity.$length)
    }
    public func entities(for identifiers: [String]) async throws -> [SampleEntity] { [] }
    public func entities(matching comparators: [NSPredicate], mode: ComparatorMode, sortedBy: [EntityQuerySort<SampleEntity>], limit: Int?) async throws -> [SampleEntity] { [] }
}

public struct SampleIntent: AppIntent {
    public static let title: LocalizedStringResource = "Sample"
    @Parameter(title: "Sample") public var sample: SampleEntity
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}
