import ActivityKit
import SwiftUI
import WidgetKit
import IOSExtShared

struct ProbeEntry: TimelineEntry { let date: Date }

struct ProbeProvider: TimelineProvider {
    func placeholder(in context: Context) -> ProbeEntry { ProbeEntry(date: Date()) }
    func getSnapshot(in context: Context, completion: @escaping (ProbeEntry) -> Void) { completion(ProbeEntry(date: Date())) }
    func getTimeline(in context: Context, completion: @escaping (Timeline<ProbeEntry>) -> Void) {
        completion(Timeline(entries: [ProbeEntry(date: Date())], policy: .never))
    }
}

struct ProbeWidget: Widget {
    var body: some WidgetConfiguration {
        StaticConfiguration(kind: "uk.co.dynacom.inix.iosext.widget", provider: ProbeProvider()) { entry in
            Text(AppGroupStore().read() ?? "-")
        }
    }
}

struct ProbeLiveActivity: Widget {
    var body: some WidgetConfiguration {
        ActivityConfiguration(for: ProbeAttributes.self) { context in
            ProgressView(value: context.state.progress)
        } dynamicIsland: { context in
            DynamicIsland {
                DynamicIslandExpandedRegion(.center) { Text(context.attributes.title) }
            } compactLeading: {
                Text("P")
            } compactTrailing: {
                Text("\(Int(context.state.progress * 100))")
            } minimal: {
                Text("P")
            }
        }
    }
}

@main
struct ProbeWidgets: WidgetBundle {
    var body: some Widget {
        ProbeWidget()
        ProbeLiveActivity()
    }
}
