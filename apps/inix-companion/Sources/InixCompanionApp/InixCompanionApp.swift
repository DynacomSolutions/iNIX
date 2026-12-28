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
                        Label("Dashboard", systemImage: "arrow.triangle.2.circlepath")
                    }

                SettingsView(model: model)
                    .tabItem {
                        Label("Settings", systemImage: "gearshape")
                    }
            }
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
