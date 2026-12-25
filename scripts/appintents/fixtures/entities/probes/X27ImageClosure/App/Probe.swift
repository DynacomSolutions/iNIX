import AppIntents

// INIX-340: DisplayRepresentation(image: closure) (iOS 27 SDK), on an entity.
@available(iOS 27.0, *)
public struct PhotoEntity: AppEntity {
    public static let typeDisplayRepresentation: TypeDisplayRepresentation = "Photo"
    public static let defaultQuery = PhotoQuery()
    public var id: String
    public var displayRepresentation: DisplayRepresentation {
        DisplayRepresentation(title: "\(id)", image: { DisplayRepresentation.Image(systemName: "photo") })
    }
}

@available(iOS 27.0, *)
public struct PhotoQuery: EntityQuery {
    public init() {}
    public func entities(for identifiers: [String]) async throws -> [PhotoEntity] { [] }
}

@available(iOS 27.0, *)
public struct PhotoIntent: AppIntent {
    public static let title: LocalizedStringResource = "Photo"
    @Parameter(title: "Photo") public var photo: PhotoEntity
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}
