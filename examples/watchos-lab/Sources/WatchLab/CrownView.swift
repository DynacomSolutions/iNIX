import ShareCore
import SwiftUI
import WatchKit

/// Digital Crown (INIX-003 row digital-crown): rotation drives a value; a tap goes through ShareCore.
struct CrownView: View {
    @Environment(LabModel.self) private var lab

    var body: some View {
        @Bindable var lab = lab
        VStack {
            Text(DateTools.decimal(lab.crown, locale: Locale(identifier: "en_GB"), fractionDigits: 1))
                .font(.title2)
            Button("Tap") {
                WKInterfaceDevice.current().play(.click)
                Task { await lab.recordTap() }
            }
        }
        .focusable()
        .digitalCrownRotation($lab.crown, from: 0, through: 100, by: 0.5, sensitivity: .medium, isContinuous: false, isHapticFeedbackEnabled: true)
        .navigationTitle("Crown")
    }
}
