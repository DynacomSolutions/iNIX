import Foundation
import InixCompanionCore
#if canImport(AppIntents)
import AppIntents

public struct RefreshInstalledAppsIntent: AppIntent {
    public static var title: LocalizedStringResource = "Refresh Installed Apps"
    public static var description = IntentDescription(
        "Refreshes all iNIX-managed Personal Team apps over the local loopback tunnel."
    )
    public static var openAppWhenRun: Bool = true

    public init() {}

    @MainActor
    public func perform() async throws -> some IntentResult & ProvidesDialog {
        let model = CompanionAppModel()
        await model.refreshAll(force: false)
        return .result(dialog: "\(model.statusBanner)")
    }
}

public struct CompanionShortcutsProvider: AppShortcutsProvider {
    public static var appShortcuts: [AppShortcut] {
        AppShortcut(
            intent: RefreshInstalledAppsIntent(),
            phrases: [
                "Refresh apps with \(.applicationName)",
                "Renew iOS profiles in \(.applicationName)",
            ],
            shortTitle: "Refresh Apps",
            systemImageName: "arrow.triangle.2.circlepath"
        )
    }
}
#endif
