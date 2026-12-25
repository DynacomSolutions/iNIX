import AppIntents
import Foundation

// INIX-463: UnitAcceleration (probably LNValueType unit 8) as @Property and @Parameter, also optional and in a query comparator.
public struct AccelEntity: AppEntity {
    public static let typeDisplayRepresentation: TypeDisplayRepresentation = "Accel"
    public static let defaultQuery = AccelQuery()
    public var id: String
    @Property(title: "Accel") public var accel: Measurement<UnitAcceleration>
    @Property(title: "Maybe") public var maybe: Measurement<UnitAcceleration>?
    public var displayRepresentation: DisplayRepresentation { DisplayRepresentation(title: "\(id)") }
}

public struct AccelQuery: EntityPropertyQuery {
    public init() {}
    nonisolated(unsafe) public static let properties = QueryProperties {
        Property(\AccelEntity.$accel) {
            EqualToComparator { NSPredicate(format: "accel = %f", $0.value) }
            GreaterThanComparator { NSPredicate(format: "accel > %f", $0.value) }
            IsBetweenComparator { NSPredicate(format: "accel BETWEEN {%f, %f}", $0.value, $1.value) }
        }
    }
    nonisolated(unsafe) public static let sortingOptions = SortingOptions { SortableBy(\AccelEntity.$accel) }
    public func entities(for identifiers: [String]) async throws -> [AccelEntity] { [] }
    public func entities(matching comparators: [NSPredicate], mode: ComparatorMode, sortedBy: [EntityQuerySort<AccelEntity>], limit: Int?) async throws -> [AccelEntity] { [] }
}

public struct AccelIntent: AppIntent {
    public static let title: LocalizedStringResource = "Accel"
    @Parameter(title: "Accel") public var accel: Measurement<UnitAcceleration>
    @Parameter(title: "Maybe") public var maybe: Measurement<UnitAcceleration>?
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}
