import AppIntents
import EntLib

// INIX-499: the framework holds a @UnionValue and an intent using it. Xcode 27.0 refuses an app parameter of the framework's union ("Unable to determine value type for type 'EntLib.LibPick'", run 40699440733), so the app only includes the package.
@available(iOS 27.0, *)
public struct AppPackage: AppIntentsPackage {
    public static var includedPackages: [any AppIntentsPackage.Type] { [LibPackage.self] }
}

@available(iOS 27.0, *)
public struct PlainIntent: AppIntent {
    public static let title: LocalizedStringResource = "Plain"
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}
