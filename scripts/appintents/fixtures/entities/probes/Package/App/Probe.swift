import AppIntents
import EntLib

// INIX-251: the app uses entities and enums of the framework as parameters.
// AppIntentsPackage tells the metadata processor to include the framework.
public struct AppPackage: AppIntentsPackage {
    public static var includedPackages: [any AppIntentsPackage.Type] { [LibPackage.self] }
}
public struct PackageIntent: AppIntent {
    public static let title: LocalizedStringResource = "Package"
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

// Enums of the app next to the library's, to see in which order Xcode lists them.
public enum ZedKind: String, AppEnum {
    case a, b
    public static let typeDisplayRepresentation: TypeDisplayRepresentation = "Zed Kind"
    public static let caseDisplayRepresentations: [ZedKind: DisplayRepresentation] = [.a: "A", .b: "B"]
}

public enum AppKind: String, AppEnum {
    case c, d
    public static let typeDisplayRepresentation: TypeDisplayRepresentation = "App Kind"
    public static let caseDisplayRepresentations: [AppKind: DisplayRepresentation] = [.c: "C", .d: "D"]
}

public struct OwnKindIntent: AppIntent {
    public static let title: LocalizedStringResource = "Own kind"
    @Parameter(title: "Zed") public var zed: ZedKind
    @Parameter(title: "App") public var app: AppKind
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}
