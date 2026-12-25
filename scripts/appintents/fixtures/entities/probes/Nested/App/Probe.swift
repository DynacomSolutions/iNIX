import AppIntents
import EntLib
import EntLib2

// INIX-423: the app uses entities of EntLib and, through it, of EntLib2.
public struct AppPackage: AppIntentsPackage {
    public static var includedPackages: [any AppIntentsPackage.Type] { [LibPackage.self] }
}
public struct NestedIntent: AppIntent {
    public static let title: LocalizedStringResource = "Nested"
    @Parameter(title: "Lib entity") public var libEntity: LibEntity
    @Parameter(title: "Other entity") public var otherEntity: OtherEntity
    @Parameter(title: "Other kind", default: .blue) public var otherKind: OtherKind
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}
