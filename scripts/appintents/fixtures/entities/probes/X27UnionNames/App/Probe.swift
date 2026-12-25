import AppIntents
import Foundation

// INIX-499: @UnionValue case names with runs of capitals and digits.
@available(iOS 27.0, *)
public struct NoteEntity: AppEntity {
    public static let typeDisplayRepresentation: TypeDisplayRepresentation = "Note"
    public static let defaultQuery = NoteQuery()
    public var id: String
    public var displayRepresentation: DisplayRepresentation { DisplayRepresentation(title: "\(id)") }
}

@available(iOS 27.0, *)
public struct NoteQuery: EntityQuery {
    public init() {}
    public func entities(for identifiers: [String]) async throws -> [NoteEntity] { [] }
}

@available(iOS 27.0, *)
@UnionValue
public enum Names: Sendable {
    case urlItem(String)
    case HTTPCase(Int)
    case parseURLNow(Double)
    case item2(Bool)
    case case2Go(NoteEntity)
    case a1B2(Date)
    case uRL(URL)
}

@available(iOS 27.0, *)
public struct NamesIntent: AppIntent {
    public static let title: LocalizedStringResource = "Names"
    @Parameter(title: "Names") public var names: Names
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}
