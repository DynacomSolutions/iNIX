import AppIntents
import WidgetKit

// INIX-204 probe: an App Intents extension target needs its own Metadata.appintents (an intent in the appex module).
enum ProbeTint: String, AppEnum {
    case red, blue
    static let typeDisplayRepresentation: TypeDisplayRepresentation = "Tint"
    static let caseDisplayRepresentations: [ProbeTint: DisplayRepresentation] = [.red: "Red", .blue: "Blue"]
}

struct ProbeConfigIntent: WidgetConfigurationIntent {
    static let title: LocalizedStringResource = "Configure probe"
    @Parameter(title: "Tint", default: .red) var tint: ProbeTint
}
