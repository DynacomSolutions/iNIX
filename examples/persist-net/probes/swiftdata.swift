import Foundation
import SwiftData

// SwiftData: @Model (SwiftDataMacros plug-in), container and schema migration plan, predicate fetch. Needs the macro plug-in at compile time.
@Model
final class Note {
    var title: String
    var created: Date
    init(title: String, created: Date = .now) { self.title = title; self.created = created }
}

enum ProbeSchemaV1: VersionedSchema {
    static let versionIdentifier = Schema.Version(1, 0, 0)
    static var models: [any PersistentModel.Type] { [Note.self] }
}

enum ProbeMigrationPlan: SchemaMigrationPlan {
    static var schemas: [any VersionedSchema.Type] { [ProbeSchemaV1.self] }
    static var stages: [MigrationStage] { [] }
}

@MainActor
func runProbe() async {
    do {
        let container = try ModelContainer(for: Note.self, migrationPlan: ProbeMigrationPlan.self, configurations: ModelConfiguration(isStoredInMemoryOnly: true))
        let context = container.mainContext
        context.insert(Note(title: "hello"))
        try context.save()
        let found = try context.fetch(FetchDescriptor<Note>(predicate: #Predicate { $0.title == "hello" }))
        print(found.count)
    } catch {
        print("container or migration failure", error)
    }
}
