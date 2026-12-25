import ShareCore
import SwiftUI
import WidgetKit

struct LabEntry: TimelineEntry {
    let date: Date
    let label: String
}

struct LabProvider: TimelineProvider {
    func placeholder(in context: Context) -> LabEntry { LabEntry(date: Date(), label: "--") }
    func getSnapshot(in context: Context, completion: @escaping @Sendable (LabEntry) -> Void) { completion(entry(Date())) }
    func getTimeline(in context: Context, completion: @escaping @Sendable (Timeline<LabEntry>) -> Void) {
        let now = Date()
        let next = DateTools.adding(days: 1, to: now, timeZone: TimeZone(identifier: "UTC")!) ?? now.addingTimeInterval(86_400)
        completion(Timeline(entries: [entry(now)], policy: .after(next)))
    }
    private func entry(_ date: Date) -> LabEntry {
        LabEntry(date: date, label: DateTools.format(date, pattern: "HH:mm", locale: Locale(identifier: "en_GB"), timeZone: TimeZone(identifier: "UTC")!))
    }
}

struct LabComplicationView: View {
    @Environment(\.widgetFamily) private var family
    let entry: LabEntry

    var body: some View {
        switch family {
        case .accessoryInline: Text("Lab \(entry.label)")
        case .accessoryRectangular: VStack(alignment: .leading) { Text("Lab"); Text(entry.label) }
        default: Text(entry.label)
        }
    }
}

struct LabComplication: Widget {
    var body: some WidgetConfiguration {
        StaticConfiguration(kind: "uk.co.dynacom.inix.watchlab.complication", provider: LabProvider()) { entry in
            LabComplicationView(entry: entry).containerBackground(.fill.tertiary, for: .widget)
        }
        .configurationDisplayName("Lab")
        .description("Time of the last timeline entry.")
        .supportedFamilies([.accessoryCircular, .accessoryRectangular, .accessoryInline, .accessoryCorner])
    }
}

@main
struct LabComplications: WidgetBundle {
    var body: some Widget { LabComplication() }
}
