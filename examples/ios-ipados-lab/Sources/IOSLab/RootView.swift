import SwiftUI
import ShareCore

enum Section: String, CaseIterable, Identifiable, Hashable {
    case permissions, documents, uikit, layout
    var id: String { rawValue }
    var title: LocalizedStringKey {
        switch self {
        case .permissions: "Permissions"
        case .documents: "Documents"
        case .uikit: "UIKit screen"
        case .layout: "Adaptive layout"
        }
    }
}

/// Sidebar and detail on iPad and regular-width iPhone, one stack on compact width.
struct RootView: View {
    @State private var selection: Section? = .permissions
    @State private var visibility = NavigationSplitViewVisibility.automatic
    @Environment(\.openWindow) private var openWindow
    @Environment(\.supportsMultipleWindows) private var multipleWindows

    var body: some View {
        NavigationSplitView(columnVisibility: $visibility) {
            List(Section.allCases, selection: $selection) { section in
                NavigationLink(value: section) { Text(section.title) }
            }
            .navigationTitle("iOS lab")
        } detail: {
            switch selection ?? .permissions {
            case .permissions: PermissionsView()
            case .documents: DocumentsView()
            case .uikit: UIKitScreen().ignoresSafeArea(edges: .bottom)
            case .layout: AdaptiveView()
            }
        }
        .toolbar {
            if multipleWindows {
                Button("New window", systemImage: "macwindow.badge.plus") { openWindow(id: SceneID.detail, value: "layout") }
            }
        }
    }
}

struct DetailView: View {
    let topic: String
    var body: some View {
        VStack {
            Text("Topic: \(topic)")
            // ShareCore is linked, not copied.
            Text("Built \(DateTools.iso8601(Date(timeIntervalSince1970: 0)))")
        }
    }
}

/// Layout that depends on size classes and the available width.
struct AdaptiveView: View {
    @Environment(\.horizontalSizeClass) private var horizontal
    @Environment(\.verticalSizeClass) private var vertical
    @Environment(\.dynamicTypeSize) private var type

    var body: some View {
        let compact = horizontal == .compact
        ScrollView {
            ViewThatFits(in: .horizontal) {
                HStack(alignment: .top, spacing: 16) { cards }
                VStack(spacing: 16) { cards }
            }
            .padding()
            Text("Width class: \(compact ? "compact" : "regular"), height class: \(vertical == .compact ? "compact" : "regular"), type \(String(describing: type))")
                .font(.footnote)
        }
        .navigationTitle("Adaptive layout")
    }

    @ViewBuilder private var cards: some View {
        ForEach(1...3, id: \.self) { n in
            RoundedRectangle(cornerRadius: 12).fill(.tint).frame(minWidth: 120, minHeight: 120).overlay(Text("Card \(n)").foregroundStyle(.white))
        }
    }
}
