import AppCore
import SwiftUI

extension EnvironmentValues {
    @Entry public var accent: String = "blue"
}

public struct CounterView: View {
    @State private var model = CounterModel()
    @Environment(\.accent) private var accent
    public init() {}
    public var body: some View {
        Button("\(accent): \(model.count)") { model.bump() }
    }
}

#Preview {
    @Previewable @State var tapped = false
    CounterView().opacity(tapped ? 0.5 : 1)
}
