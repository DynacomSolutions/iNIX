import SwiftUI

struct RootView: View {
    @Environment(LabModel.self) private var lab

    var body: some View {
        NavigationStack {
            List {
                NavigationLink("Digital Crown", destination: CrownView())
                NavigationLink("Workout", destination: WorkoutView())
                NavigationLink("Notifications", destination: NotificationView())
                NavigationLink("Connectivity", destination: ConnectivityView())
                Text(lab.status).font(.footnote)
            }
            .navigationTitle("Lab")
        }
    }
}
