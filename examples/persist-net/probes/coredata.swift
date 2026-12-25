import CoreData
import Foundation

// Core Data over a compiled model (Fixture.momd from scripts/appletools/coredata.py, two versions) with lightweight migration and file protection.
func runProbe() async {
    guard let url = Bundle.main.url(forResource: "Fixture", withExtension: "momd"), let model = NSManagedObjectModel(contentsOf: url) else {
        print("model missing from the bundle")
        return
    }
    let container = NSPersistentContainer(name: "Fixture", managedObjectModel: model)
    let description = NSPersistentStoreDescription()
    description.type = NSSQLiteStoreType
    description.shouldMigrateStoreAutomatically = true
    description.shouldInferMappingModelAutomatically = true
#if !os(macOS)
    // NSPersistentStoreFileProtectionKey is unavailable on macOS (found by this probe's first macOS build).
    description.setOption(FileProtectionType.complete as NSObject, forKey: NSPersistentStoreFileProtectionKey)
#endif
    container.persistentStoreDescriptions = [description]
    container.loadPersistentStores { _, error in
        if let e = error as NSError? { print("migration or store failure", e.domain, e.code == NSMigrationMissingMappingModelError, e.code == NSPersistentStoreIncompatibleVersionHashError) }
    }
    let context = container.newBackgroundContext()
    await context.perform {
        let author = NSEntityDescription.insertNewObject(forEntityName: "Author", into: context)
        author.setValue("Ada", forKey: "name")
        let request = NSFetchRequest<NSManagedObject>(entityName: "Book")
        request.predicate = NSPredicate(format: "author.name == %@", "Ada")
        print((try? context.fetch(request))?.count ?? -1, (try? context.save()) != nil)
    }
}
