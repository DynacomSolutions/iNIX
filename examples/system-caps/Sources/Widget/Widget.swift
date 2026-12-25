import SwiftUI
import WidgetKit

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
        StaticConfiguration(kind: "uk.co.dynacom.inix.syscaps.widget", provider: ProbeProvider()) { entry in
            Text(entry.date, style: .time)
        }
    }
}

@main
struct ProbeWidgets: WidgetBundle {
    var body: some Widget { ProbeWidget() }
}
