import SwiftUI

/// What this Mac and this build are, so that a tester can copy the values into a report.
struct DetailsView: View {
    private var rows: [(String, String)] {
        let info = Bundle.main.infoDictionary ?? [:]
        let version = info["CFBundleShortVersionString"] as? String ?? "unknown"
        let build = info["CFBundleVersion"] as? String ?? "unknown"
        return [
            ("macOS", ProcessInfo.processInfo.operatingSystemVersionString),
            ("App version", "\(version) (\(build))"),
            ("Built with", info["DTXcode"] as? String ?? "unknown"),
            ("Location", Bundle.main.bundlePath),
        ]
    }

    var body: some View {
        Grid(alignment: .leadingFirstTextBaseline, horizontalSpacing: 16, verticalSpacing: 10) {
            ForEach(rows, id: \.0) { name, value in
                GridRow {
                    Text(name).foregroundStyle(.secondary).gridColumnAlignment(.trailing)
                    Text(value).textSelection(.enabled).lineLimit(3)
                }
            }
        }
        .padding(24)
        .frame(width: 440)
    }
}
