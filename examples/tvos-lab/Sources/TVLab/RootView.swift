import SwiftUI

struct RootView: View {
    @Environment(RemoteLog.self) private var remote
    @Namespace private var focusScope
    @FocusState private var focused: Field?
    @State private var tab = Tab.focus

    enum Tab: Hashable { case focus, player, controllers }
    enum Field: Hashable { case play, pause, row(Int) }

    var body: some View {
        TabView(selection: $tab) {
            focusTab.tabItem { Label("Focus", systemImage: "scope") }.tag(Tab.focus)
            PlayerScreen().tabItem { Label("Player", systemImage: "play.tv") }.tag(Tab.player)
            ControllersView().tabItem { Label("Controllers", systemImage: "gamecontroller") }.tag(Tab.controllers)
        }
    }

    // Focus engine (SwiftUI side): focus sections, default focus, FocusState, and Siri Remote commands.
    private var focusTab: some View {
        NavigationStack {
            VStack(spacing: 40) {
                HStack(spacing: 40) {
                    Button("Play") { remote.note("select: play") }
                        .focused($focused, equals: .play)
                        .prefersDefaultFocus(true, in: focusScope)
                    Button("Pause") { remote.note("select: pause") }
                        .focused($focused, equals: .pause)
                }
                .focusSection()

                HStack(spacing: 40) {
                    ForEach(0..<4, id: \.self) { i in
                        Text("Card \(i)")
                            .padding(40)
                            .focusable()
                            .focused($focused, equals: .row(i))
                    }
                }
                .focusSection()

                // A UIKit collection view with its own focus guide, hosted in SwiftUI.
                FocusCollection { remote.note($0) }
                    .frame(height: 260)

                Poster(title: "Poster").frame(width: 300, height: 300)

                ForEach(remote.lines, id: \.self) { Text($0).font(.caption) }
                Text(remote.stamp).font(.caption2)
            }
            .focusScope(focusScope)
            .onMoveCommand { remote.note("move \($0)") }
            .onPlayPauseCommand { remote.note("play/pause") }
            .onExitCommand { remote.note("menu") }
            .navigationTitle("tvOS lab")
        }
    }
}
