import AppIntents
import ExtensionFoundation
import IOSExtShared

struct StoreIntent: AppIntent {
    static let title: LocalizedStringResource = "Store a value"
    @Parameter(title: "Value") var value: String
    func perform() async throws -> some IntentResult {
        AppGroupStore().write(value)
        return .result()
    }
}

@main
struct ProbeIntentsExtension: AppIntentsExtension {}
