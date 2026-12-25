import AppIntents
import Foundation

// INIX-423: EntityPropertyQuery with comparators and sorting options.
public struct TaskEntity: AppEntity {
    public static let typeDisplayRepresentation: TypeDisplayRepresentation = "Task"
    public static let defaultQuery = TaskQuery()
    public var id: String
    @Property(title: "Name") public var name: String
    @Property(title: "Count") public var count: Int
    @Property(title: "Due") public var due: Date
    @Property(title: "Done") public var done: Bool
    public var displayRepresentation: DisplayRepresentation { DisplayRepresentation(title: "\(name)") }
}

public struct TaskQuery: EntityPropertyQuery {
    public init() {}
    nonisolated(unsafe) public static let properties = QueryProperties {
        Property(\TaskEntity.$name) {
            EqualToComparator { NSPredicate(format: "name = %@", $0) }
            ContainsComparator { NSPredicate(format: "name CONTAINS %@", $0) }
        }
        Property(\TaskEntity.$count) {
            LessThanComparator { NSPredicate(format: "count < %d", $0) }
            GreaterThanComparator { NSPredicate(format: "count > %d", $0) }
        }
        Property(\TaskEntity.$due) {
            IsBetweenComparator { NSPredicate(format: "due BETWEEN {%@, %@}", $0 as NSDate, $1 as NSDate) }
        }
        Property(\TaskEntity.$done) {
            EqualToComparator { NSPredicate(format: "done = %d", $0) }
        }
    }
    nonisolated(unsafe) public static let sortingOptions = SortingOptions {
        SortableBy(\TaskEntity.$name)
        SortableBy(\TaskEntity.$due)
    }
    public func entities(for identifiers: [String]) async throws -> [TaskEntity] { [] }
    public func entities(matching comparators: [NSPredicate], mode: ComparatorMode, sortedBy: [EntityQuerySort<TaskEntity>], limit: Int?) async throws -> [TaskEntity] { [] }
}

public struct TaskIntent: AppIntent {
    public static let title: LocalizedStringResource = "Task"
    @Parameter(title: "Task") public var task: TaskEntity
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}
