import Foundation
import InixCompanionCore
#if canImport(AppIntents)
import AppIntents

public struct RefreshInstalledAppsIntent: AppIntent {
    private static var currentLanguage: AppLanguage {
        AppLanguage.resolve(storedValue: UserDefaults.standard.string(forKey: AppLanguage.defaultsKey))
    }

    public static var title: LocalizedStringResource {
        LocalizedStringResource(
            stringLiteral: CompanionLocalizer.text("intent.refresh.title", language: currentLanguage)
        )
    }

    public static var description: IntentDescription {
        IntentDescription(
            stringLiteral: CompanionLocalizer.text("intent.refresh.description", language: currentLanguage)
        )
    }

    public static let openAppWhenRun: Bool = true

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
        let lang = AppLanguage.resolve(storedValue: UserDefaults.standard.string(forKey: AppLanguage.defaultsKey))
        let shortTitle = CompanionLocalizer.text("intent.refresh.short_title", language: lang)
        return [
            AppShortcut(
                intent: RefreshInstalledAppsIntent(),
                phrases: [
                    "Refresh apps with \(.applicationName)",
                    "Renew iOS profiles in \(.applicationName)",
                ],
                shortTitle: LocalizedStringResource(stringLiteral: shortTitle),
                systemImageName: "arrow.triangle.2.circlepath"
            )
        ]
    }
}
#endif
