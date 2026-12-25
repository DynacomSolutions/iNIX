import SwiftUI
import Observation

// SwiftUI probes shared by iOS, tvOS and macOS. Compile-only: nothing here has run.

@Observable
final class ProbeState {
    var count = 0
    var path: [Int] = []
}

/// probe: swiftui-a11y. Labels, hint, value, traits, custom action, rotor, grouping.
struct A11yProbeView: View {
    @Bindable var state: ProbeState
    var body: some View {
        VStack {
            Text("Counter")
                .accessibilityAddTraits(.isHeader)
            Button("Add") { state.count += 1 }
                .accessibilityLabel("Add one")
                .accessibilityHint("Increases the counter")
                .accessibilityValue("\(state.count)")
                .accessibilityAddTraits(.isButton)
                .accessibilityRemoveTraits(.isImage)
                .accessibilityAction(named: "Reset") { state.count = 0 }
            List(0..<3, id: \.self) { i in Text("Row \(i)").accessibilityIdentifier("row-\(i)") }
                .accessibilityRotor("Rows") {
                    ForEach(0..<3, id: \.self) { i in AccessibilityRotorEntry("Row \(i)", id: i) }
                }
        }
        .accessibilityElement(children: .contain)
    }
}

/// probe: swiftui-dynamic-type and swiftui-reduce-motion.
struct DynamicTypeProbeView: View {
    @ScaledMetric(relativeTo: .body) private var spacing = 8.0
    @Environment(\.dynamicTypeSize) private var size
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var flag = false
    var body: some View {
        VStack(spacing: spacing) {
            Text("Body text").font(.body)
            Text("Title").font(.title).dynamicTypeSize(...DynamicTypeSize.accessibility3)
            if size.isAccessibilitySize { Text("Large accessibility size") }
            Circle().frame(width: 20, height: 20).offset(x: flag ? 10 : 0)
                .animation(reduceMotion ? nil : .easeInOut, value: flag)
            Button("Toggle") { withAnimation(reduceMotion ? nil : .default) { flag.toggle() } }
        }
    }
}

/// probe: swiftui-l10n-rtl. Localised keys, plural via format argument, locale environment, layout direction.
struct LocalisationProbeView: View {
    @Environment(\.layoutDirection) private var direction
    @Environment(\.locale) private var locale
    let count: Int
    var body: some View {
        VStack(alignment: .leading) {
            Text("probe.title")
            Text("probe.items \(count)")
            Text(LocalizedStringResource("probe.greeting", defaultValue: "Hello"))
            Text(Double(count), format: .number.precision(.fractionLength(2)))
            Text(direction == .rightToLeft ? "rtl" : "ltr").accessibilityHidden(true)
            HStack { Image(systemName: "chevron.forward"); Text(locale.identifier) }
        }
        .environment(\.layoutDirection, .rightToLeft)
    }
}

/// probe: swiftui-navstack. Value-based navigation with an observable path.
struct NavigationProbeView: View {
    @Bindable var state: ProbeState
    var body: some View {
        NavigationStack(path: $state.path) {
            List(0..<3, id: \.self) { i in NavigationLink("Item \(i)", value: i) }
                .navigationTitle("Items")
                .navigationDestination(for: Int.self) { i in Text("Detail \(i)") }
        }
    }
}

struct ProbeRoot: View {
    @State private var state = ProbeState()
    var body: some View {
        TabView {
            A11yProbeView(state: state)
            DynamicTypeProbeView()
            LocalisationProbeView(count: Plurals.category(for: state.count, language: "en") == .one ? 1 : state.count)
            NavigationProbeView(state: state)
        }
    }
}
