import AppIntents
import EntLib

// INIX-251: the app uses entities and enums of the framework as parameters.
// AppIntentsPackage tells the metadata processor to include the framework.
public struct AppPackage: AppIntentsPackage {
    public static var includedPackages: [any AppIntentsPackage.Type] { [LibPackage.self] }
}
public struct CrossIntent: AppIntent {
    public static let title: LocalizedStringResource = "Cross"
    @Parameter(title: "Entity") public var entity: LibEntity
    @Parameter(title: "Optional entity") public var optionalEntity: LibEntity?
    @Parameter(title: "Entities") public var entities: [LibEntity]
    @Parameter(title: "Search") public var search: SearchEntity
    @Parameter(title: "Kind") public var kind: LibKind
    @Parameter(title: "Default one", default: .one) public var kindOne: LibKind
    @Parameter(title: "Default two", default: .two) public var kindTwo: LibKind
    @Parameter(title: "Default three", default: .three) public var kindThree: LibKind
    @Parameter(title: "Optional kind") public var optionalKind: LibKind?
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}
