import CoreData
import Foundation

// Prints Core Data version hashes of programmatically built entities and properties (4.INIX-127), to recover how the 32-byte hash is formed.
func hex(_ d: Data) -> String { d.map { String(format: "%02x", $0) }.joined() }
func attr(_ n: String, _ t: NSAttributeType = .stringAttributeType, optional: Bool = true) -> NSAttributeDescription {
    let a = NSAttributeDescription(); a.name = n; a.attributeType = t; a.isOptional = optional; return a
}
func entity(_ n: String, _ props: [NSPropertyDescription] = [], _ tweak: (NSEntityDescription) -> Void = { _ in }) -> NSEntityDescription {
    let e = NSEntityDescription(); e.name = n; e.properties = props; tweak(e)
    return e
}
func show(_ label: String, _ e: NSEntityDescription) {
    print("HASH entity \(label) \(hex(e.versionHash))")
    for p in e.properties { print("HASH property \(label).\(p.name) \(hex(p.versionHash))") }
}
var models: [NSManagedObjectModel] = []  // an entity hash needs the entity in a model; one model each keeps repeated names apart
func add(_ label: String, _ e: NSEntityDescription) { let m = NSManagedObjectModel(); m.entities = [e]; models.append(m); show(label, e) }

add("empty-A", entity("A"))
add("empty-B", entity("B"))
add("empty-AA", entity("AA"))
add("A-x-string-opt", entity("A", [attr("x")]))
add("A-x-string-req", entity("A", [attr("x", optional: false)]))
add("A-y-string-opt", entity("A", [attr("y")]))
add("A-xy", entity("A", [attr("x"), attr("y")]))
add("A-yx", entity("A", [attr("y"), attr("x")]))
let types: [(String, NSAttributeType)] = [("undefined", .undefinedAttributeType), ("i16", .integer16AttributeType), ("i32", .integer32AttributeType), ("i64", .integer64AttributeType),
    ("dec", .decimalAttributeType), ("dbl", .doubleAttributeType), ("flt", .floatAttributeType), ("str", .stringAttributeType), ("bool", .booleanAttributeType),
    ("date", .dateAttributeType), ("bin", .binaryDataAttributeType), ("uuid", .UUIDAttributeType), ("uri", .URIAttributeType), ("trans", .transformableAttributeType)]
for (n, t) in types { add("A-x-\(n)", entity("A", [attr("x", t)])) }
add("A-x-transient", entity("A", [{ let a = attr("x"); a.isTransient = true; return a }()]))
add("A-x-default", entity("A", [{ let a = attr("x"); a.defaultValue = "d"; return a }()]))
add("A-x-renaming", entity("A", [{ let a = attr("x"); a.renamingIdentifier = "old"; return a }()]))
add("A-x-modifier", entity("A", [{ let a = attr("x"); a.versionHashModifier = "mod"; return a }()]))
add("A-x-userinfo", entity("A", [{ let a = attr("x"); a.userInfo = ["k": "v"]; return a }()]))
add("A-x-indexedspot", entity("A", [{ let a = attr("x"); a.isIndexedBySpotlight = true; return a }()]))
add("A-x-external", entity("A", [{ let a = attr("x", .binaryDataAttributeType); a.allowsExternalBinaryDataStorage = true; return a }()]))
add("A-x-minmax", entity("A", [{ let a = attr("x", .integer32AttributeType); a.setValidationPredicates([NSPredicate(format: "SELF >= 1")], withValidationWarnings: ["bad"]); return a }()]))
add("A-modifier", entity("A", [attr("x")]) { $0.versionHashModifier = "mod" })
add("A-class", entity("A", [attr("x")]) { $0.managedObjectClassName = "Foo" })
add("A-abstract", entity("A", [attr("x")]) { $0.isAbstract = true })
add("A-userinfo", entity("A", [attr("x")]) { $0.userInfo = ["k": "v"] })
add("A-renaming", entity("A", [attr("x")]) { $0.renamingIdentifier = "old" })
add("A-unique", entity("A", [attr("x")]) { $0.uniquenessConstraints = [["x"]] })
add("A-index", entity("A", [attr("x")]) { e in
    let el = NSFetchIndexElementDescription(property: e.properties[0], collationType: .binary)
    e.indexes = [NSFetchIndexDescription(name: "i", elements: [el])] })
// relationships
let ra = entity("RA"), rb = entity("RB")
let r1 = NSRelationshipDescription(); r1.name = "toB"; r1.destinationEntity = rb; r1.minCount = 0; r1.maxCount = 1; r1.deleteRule = .nullifyDeleteRule; r1.isOptional = true
let r2 = NSRelationshipDescription(); r2.name = "toA"; r2.destinationEntity = ra; r2.minCount = 0; r2.maxCount = 0; r2.deleteRule = .cascadeDeleteRule; r2.isOptional = true
r1.inverseRelationship = r2; r2.inverseRelationship = r1
ra.properties = [r1]; rb.properties = [r2]
let rm = NSManagedObjectModel(); rm.entities = [ra, rb]
show("rel-RA", ra); show("rel-RB", rb)
r1.deleteRule = .cascadeDeleteRule; show("rel-RA-cascade", ra)
r1.isOrdered = true; show("rel-RA-ordered", ra)
// inheritance
let p = entity("P", [attr("x")]), c = entity("C", [attr("y")])
p.subentities = [c]
let im = NSManagedObjectModel(); im.entities = [p, c]
show("inh-P", p); show("inh-C", c)

// ---- more property and entity variations (second batch) ----
func prop(_ label: String, _ name: String, _ t: NSAttributeType = .stringAttributeType, optional: Bool = true, _ tweak: (NSAttributeDescription) -> Void = { _ in }) {
    let a = attr(name, t, optional: optional); tweak(a); add("P-\(label)", entity("E", [a]))
}
prop("name-xx", "xx"); prop("name-name", "name"); prop("name-X", "X"); prop("name-y", "y")
for (n, t) in types { prop("req-\(n)", "x", t, optional: false) }
prop("req-transient", "x", optional: false) { $0.isTransient = true }
prop("indexed", "x") { $0.isIndexed = true }
prop("cloud", "x") { $0.allowsCloudEncryption = true }
prop("history", "x") { $0.preservesValueInHistoryOnDeletion = true }
prop("class-name", "x", .transformableAttributeType) { $0.attributeValueClassName = "NSArray" }
prop("transformer", "x", .transformableAttributeType) { $0.valueTransformerName = "NSSecureUnarchiveFromData" }
prop("modifier-empty", "x") { $0.versionHashModifier = "" }
prop("modifier-a", "x") { $0.versionHashModifier = "a" }
prop("modifier-ab", "x") { $0.versionHashModifier = "ab" }
prop("external-binary-req", "x", .binaryDataAttributeType, optional: false) { $0.allowsExternalBinaryDataStorage = true }
add("E-modifier-a", entity("E", [attr("x")]) { $0.versionHashModifier = "a" })
add("E-modifier-empty", entity("E", [attr("x")]) { $0.versionHashModifier = "" })
add("E-unique-x", entity("E", [attr("x"), attr("y")]) { $0.uniquenessConstraints = [["x"]] })
add("E-unique-y", entity("E", [attr("x"), attr("y")]) { $0.uniquenessConstraints = [["y"]] })
add("E-unique-xy", entity("E", [attr("x"), attr("y")]) { $0.uniquenessConstraints = [["x", "y"]] })
add("E-unique-x-y", entity("E", [attr("x"), attr("y")]) { $0.uniquenessConstraints = [["x"], ["y"]] })
add("E-abstract", entity("E", [attr("x")]) { $0.isAbstract = true })
add("E-abstract-empty", entity("E") { $0.isAbstract = true })
add("E-plain", entity("E", [attr("x")]))
add("E-empty", entity("E"))
add("E-name-EE", entity("EE", [attr("x")]))
// relationships: one pair per variation
func relPair(_ label: String, _ tweak: (NSRelationshipDescription, NSRelationshipDescription) -> Void) {
    let ea = entity("RA"), eb = entity("RB")
    let r1 = NSRelationshipDescription(); r1.name = "toB"; r1.destinationEntity = eb; r1.minCount = 0; r1.maxCount = 1; r1.deleteRule = .nullifyDeleteRule; r1.isOptional = true
    let r2 = NSRelationshipDescription(); r2.name = "toA"; r2.destinationEntity = ea; r2.minCount = 0; r2.maxCount = 0; r2.deleteRule = .nullifyDeleteRule; r2.isOptional = true
    r1.inverseRelationship = r2; r2.inverseRelationship = r1
    tweak(r1, r2)
    ea.properties = [r1]; eb.properties = [r2]
    let m = NSManagedObjectModel(); m.entities = [ea, eb]; models.append(m)
    show("R-\(label)-RA", ea); show("R-\(label)-RB", eb)
}
relPair("base") { _, _ in }
relPair("required") { a, _ in a.isOptional = false }
relPair("delete-deny") { a, _ in a.deleteRule = .denyDeleteRule }
relPair("delete-noaction") { a, _ in a.deleteRule = .noActionDeleteRule }
relPair("max-5") { a, _ in a.maxCount = 5 }
relPair("min-1") { a, _ in a.minCount = 1 }
relPair("many-both") { a, _ in a.maxCount = 0 }
relPair("ordered") { a, _ in a.isOrdered = true }
relPair("name-toBB") { a, _ in a.name = "toBB" }
relPair("transient") { a, _ in a.isTransient = true }
relPair("modifier") { a, _ in a.versionHashModifier = "m" }
// inheritance
let pp = entity("P", [attr("x")]), cc = entity("C", [attr("y")]), ee = entity("C2", [attr("z")])
pp.subentities = [cc, ee]; pp.isAbstract = true
let im2 = NSManagedObjectModel(); im2.entities = [pp, cc, ee]; models.append(im2)
show("inh2-P", pp); show("inh2-C", cc); show("inh2-C2", ee)
