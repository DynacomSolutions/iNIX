import AppIntents
import Foundation

// INIX-463: a macOS app target (not iOS with macOS annotations): an intent, an entity with a query, an enum, a measurement and a shortcut.
public enum Size: String, AppEnum {
    case small, large
    public static let typeDisplayRepresentation: TypeDisplayRepresentation = "Size"
    public static let caseDisplayRepresentations: [Size: DisplayRepresentation] = [.small: "Small", .large: "Large"]
}

public struct ThingEntity: AppEntity {
    public static let typeDisplayRepresentation: TypeDisplayRepresentation = "Thing"
    public static let defaultQuery = ThingQuery()
    public var id: String
    @Property(title: "Weight") public var weight: Measurement<UnitMass>
    public var displayRepresentation: DisplayRepresentation { DisplayRepresentation(title: "\(id)") }
}

public struct ThingQuery: EntityQuery {
    public init() {}
    public func entities(for identifiers: [String]) async throws -> [ThingEntity] { [] }
}

public struct ThingIntent: AppIntent {
    public static let title: LocalizedStringResource = "Thing"
    @Parameter(title: "Thing") public var thing: ThingEntity
    @Parameter(title: "Size") public var size: Size
    @Parameter(title: "Length") public var length: Measurement<UnitLength>
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}

public struct Shortcuts: AppShortcutsProvider {
    public static var appShortcuts: [AppShortcut] {
        AppShortcut(intent: ThingIntent(), phrases: ["Do thing in \(.applicationName)"], shortTitle: "Thing", systemImageName: "star")
    }
}
