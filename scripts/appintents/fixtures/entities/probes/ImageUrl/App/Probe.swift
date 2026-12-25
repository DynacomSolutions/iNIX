import AppIntents
import Foundation

// INIX-423: DisplayRepresentation.Image(url:) and Image(data:) on an entity and on enum cases.
public struct PictureEntity: AppEntity {
    public static let typeDisplayRepresentation: TypeDisplayRepresentation = "Picture"
    public static let defaultQuery = PictureQuery()
    public var id: String
    public var displayRepresentation: DisplayRepresentation {
        DisplayRepresentation(title: "\(id)", image: .init(url: URL(string: "https://example.com/p.png")!))
    }
}
public struct PictureQuery: EntityQuery {
    public init() {}
    public func entities(for identifiers: [String]) async throws -> [PictureEntity] { [] }
}

public enum Frame: String, AppEnum {
    case remote, sized, bytes, circular, templated
    public static let typeDisplayRepresentation: TypeDisplayRepresentation = "Frame"
    public static let caseDisplayRepresentations: [Frame: DisplayRepresentation] = [
        .remote: DisplayRepresentation(title: "Remote", image: .init(url: URL(string: "https://example.com/r.png")!)),
        .sized: DisplayRepresentation(title: "Sized", image: .init(url: URL(string: "https://example.com/s.png")!, width: 32, height: 16)),
        .bytes: DisplayRepresentation(title: "Bytes", image: .init(data: Data([1, 2, 3]))),
        .circular: DisplayRepresentation(title: "Circular", image: .init(url: URL(string: "https://example.com/c.png")!, displayStyle: .circular)),
        .templated: DisplayRepresentation(title: "Templated", image: .init(data: Data([4]), isTemplate: true))]
}

public struct PictureIntent: AppIntent {
    public static let title: LocalizedStringResource = "Picture"
    @Parameter(title: "Picture") public var picture: PictureEntity
    @Parameter(title: "Frame") public var frame: Frame
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}
