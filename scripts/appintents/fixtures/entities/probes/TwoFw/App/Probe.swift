import AppIntents
import EntLib
import EntLib2

// INIX-423: two frameworks, both included by the app's package.
public struct AppPackage: AppIntentsPackage {
    public static var includedPackages: [any AppIntentsPackage.Type] { [LibPackage.self, OtherPackage.self] }
}
public struct TwoIntent: AppIntent {
    public static let title: LocalizedStringResource = "Two"
    @Parameter(title: "Lib entity") public var libEntity: LibEntity
    @Parameter(title: "Other entity") public var otherEntity: OtherEntity
    @Parameter(title: "Lib kind", default: .two) public var libKind: LibKind
    @Parameter(title: "Other kind", default: .blue) public var otherKind: OtherKind
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}
