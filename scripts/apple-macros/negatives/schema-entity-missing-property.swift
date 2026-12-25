// EXPECT: schema '.mail.account' requires property 'emailAddress', which this type does not declare
import AppIntents
@AppEntity(schema: .mail.account) struct Account {
    static let defaultQuery = Q()
    let id: String
    var name: String
    var displayRepresentation: DisplayRepresentation { "a" }
}
struct Q: EntityQuery { func entities(for identifiers: [String]) async throws -> [Account] { [] } }
