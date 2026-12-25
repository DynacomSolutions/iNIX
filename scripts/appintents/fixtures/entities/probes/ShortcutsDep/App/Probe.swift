import AppIntents
import EntLib

// INIX-423: the app has its own intent and includes the dependency's package, which holds the App Shortcuts provider.
public struct AppPackage: AppIntentsPackage {
    public static var includedPackages: [any AppIntentsPackage.Type] { [LibPackage.self] }
}
public struct AppIntent1: AppIntent {
    public static let title: LocalizedStringResource = "App intent"
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}
