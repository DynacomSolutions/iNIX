import AppIntents
import Foundation

// INIX-423: more EntityPropertyQuery forms: every comparator, optional, Double, URL and enum properties, combined with EntityStringQuery and EnumerableEntityQuery.
public enum Level: String, AppEnum {
    case low, high
    public static let typeDisplayRepresentation: TypeDisplayRepresentation = "Level"
    public static let caseDisplayRepresentations: [Level: DisplayRepresentation] = [.low: "Low", .high: "High"]
}

public struct GadgetEntity: AppEntity {
    public static let typeDisplayRepresentation: TypeDisplayRepresentation = "Gadget"
    public static let defaultQuery = GadgetQuery()
    public var id: String
    @Property(title: "Label") public var label: String
    @Property(title: "Note") public var note: String?
    @Property(title: "Weight") public var weight: Double
    @Property(title: "Link") public var link: URL
    @Property(title: "Level") public var level: Level
    @Property(title: "Rank") public var rank: Int?
    public var displayRepresentation: DisplayRepresentation { DisplayRepresentation(title: "\(id)") }
}

public struct GadgetQuery: EntityPropertyQuery, EntityStringQuery {
    public init() {}
    nonisolated(unsafe) public static let properties = QueryProperties {
        Property(\GadgetEntity.$label) {
            EqualToComparator { NSPredicate(format: "label = %@", $0) }
            NotEqualToComparator { NSPredicate(format: "label != %@", $0) }
            HasPrefixComparator { NSPredicate(format: "label BEGINSWITH %@", $0) }
            HasSuffixComparator { NSPredicate(format: "label ENDSWITH %@", $0) }
        }
        Property(\GadgetEntity.$weight) {
            LessThanOrEqualToComparator { NSPredicate(format: "weight <= %f", $0) }
            GreaterThanOrEqualToComparator { NSPredicate(format: "weight >= %f", $0) }
            IsBetweenComparator { NSPredicate(format: "weight BETWEEN {%f, %f}", $0, $1) }
        }
        Property(\GadgetEntity.$level) {
            EqualToComparator { NSPredicate(format: "level = %@", $0.rawValue) }
        }
        Property(\GadgetEntity.$rank) {
            EqualToComparator { NSPredicate(format: "rank = %d", $0 ?? 0) }
        }
    }
    nonisolated(unsafe) public static let sortingOptions = SortingOptions {
        SortableBy(\GadgetEntity.$weight)
    }
    public func entities(for identifiers: [String]) async throws -> [GadgetEntity] { [] }
    public func entities(matching string: String) async throws -> [GadgetEntity] { [] }
    public func entities(matching comparators: [NSPredicate], mode: ComparatorMode, sortedBy: [EntityQuerySort<GadgetEntity>], limit: Int?) async throws -> [GadgetEntity] { [] }
}

public struct WidgetEntity: AppEntity {
    public static let typeDisplayRepresentation: TypeDisplayRepresentation = "Widget"
    public static let defaultQuery = WidgetQuery()
    public var id: String
    @Property(title: "Size") public var size: Int
    public var displayRepresentation: DisplayRepresentation { DisplayRepresentation(title: "\(id)") }
}

public struct WidgetQuery: EntityPropertyQuery, EnumerableEntityQuery {
    public init() {}
    public static var findIntentDescription: IntentDescription? { nil }
    nonisolated(unsafe) public static let properties = QueryProperties {
        Property(\WidgetEntity.$size) {
            EqualToComparator { NSPredicate(format: "size = %d", $0) }
        }
    }
    nonisolated(unsafe) public static let sortingOptions = SortingOptions {
        SortableBy(\WidgetEntity.$size)
    }
    public func entities(for identifiers: [String]) async throws -> [WidgetEntity] { [] }
    public func allEntities() async throws -> [WidgetEntity] { [] }
    public func entities(matching comparators: [NSPredicate], mode: ComparatorMode, sortedBy: [EntityQuerySort<WidgetEntity>], limit: Int?) async throws -> [WidgetEntity] { [] }
}

public struct GadgetIntent: AppIntent {
    public static let title: LocalizedStringResource = "Gadget"
    @Parameter(title: "Gadget") public var gadget: GadgetEntity
    @Parameter(title: "Widget") public var widget: WidgetEntity
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}
