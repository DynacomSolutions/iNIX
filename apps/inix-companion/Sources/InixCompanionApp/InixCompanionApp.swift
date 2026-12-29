import SwiftUI
import InixCompanionCore

@main
struct InixCompanionApp: App {
    @StateObject private var model = CompanionAppModel()

    init() {
        BackgroundRefreshManager.shared.registerTasks()
    }

    var body: some Scene {
        WindowGroup {
            TabView {
                DashboardView(model: model)
                    .tabItem {
                        Label(model.tr("tab.dashboard"), systemImage: "arrow.triangle.2.circlepath")
                    }

                SettingsView(model: model)
                    .tabItem {
                        Label(model.tr("tab.settings"), systemImage: "gearshape")
                    }
            }
            .environment(\.locale, model.language.locale)
            .onOpenURL { url in
                Task {
                    await model.handleIncomingURL(url)
                }
            }
            .onAppear {
                BackgroundRefreshManager.shared.scheduleNextRefresh()
            }
            .task {
                await model.reloadInstalledProfile()
            }
        }
    }
}
