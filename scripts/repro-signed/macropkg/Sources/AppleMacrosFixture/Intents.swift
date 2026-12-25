import AppIntents

public struct PlaceEntity: AppEntity {
    public static let typeDisplayRepresentation: TypeDisplayRepresentation = "Place"
    public static let defaultQuery = PlaceQuery()
    public var id: String
    public init(id: String) { self.id = id }
    public var displayRepresentation: DisplayRepresentation { "place" }
    @ComputedProperty(title: "Name") public var name: String { id.uppercased() }
    @ComputedProperty(title: "Nickname") public var nickname: String { get { id } set { _ = newValue } }
    @DeferredProperty(title: "Crowd") public var crowd: Int { get async throws { 3 } }
}

public struct PlaceQuery: EntityQuery {
    public init() {}
    public func entities(for identifiers: [String]) async throws -> [PlaceEntity] { identifiers.map(PlaceEntity.init) }
}

public struct PersonEntity: AppEntity {
    public static let typeDisplayRepresentation: TypeDisplayRepresentation = "Person"
    public static let defaultQuery = PersonQuery()
    public var id: String
    public init(id: String) { self.id = id }
    public var displayRepresentation: DisplayRepresentation { "person" }
}

public struct PersonQuery: EntityQuery {
    public init() {}
    public func entities(for identifiers: [String]) async throws -> [PersonEntity] { identifiers.map(PersonEntity.init) }
}

@available(iOS 27, macOS 27, *)
@UnionValue
public enum Subject {
    case place(PlaceEntity)
    case person(PersonEntity)
}
