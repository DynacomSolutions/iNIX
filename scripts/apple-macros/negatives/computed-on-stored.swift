// EXPECT: requires a computed 'var' property with an explicit type
import AppIntents
struct E: AppEntity {
    static let typeDisplayRepresentation: TypeDisplayRepresentation = "E"
    static let defaultQuery = Q()
    var id: String
    var displayRepresentation: DisplayRepresentation { "e" }
    @ComputedProperty var name: String = "x"
}
struct Q: EntityQuery { func entities(for identifiers: [String]) async throws -> [E] { [] } }
