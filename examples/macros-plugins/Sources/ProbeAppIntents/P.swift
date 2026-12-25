import AppIntents

@available(iOS 26, macOS 26, *)
struct ProbeEntity: AppEntity {
    static let typeDisplayRepresentation: TypeDisplayRepresentation = "Probe"
    static let defaultQuery = ProbeQuery()
    var id: String
    var displayRepresentation: DisplayRepresentation { "probe" }
    @ComputedProperty(title: "Name") var name: String { "n" }
}

@available(iOS 26, macOS 26, *)
struct ProbeQuery: EntityQuery {
    func entities(for identifiers: [String]) async throws -> [ProbeEntity] { [] }
}
