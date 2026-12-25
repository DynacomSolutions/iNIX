import CoreData
import Foundation

// Writes xcmapping.xml files for mapc (4.INIX-127). mapc opens that file as a Core Data XML persistent store whose model is Xcode's XDDevMappingModel
// (IDEModelFoundation.framework), so the files are made by saving objects of that model to an NSXMLStoreType store.
// sourceModelData and destinationModelData hold the XML of the two xcdatamodel `contents` files (mapc runs cdtool on them); the transient model properties are placeholders.
// Usage: genmap <XDDevMappingModel.mom> <source contents> <destination contents> <out dir>
setvbuf(stdout, nil, _IONBF, 0)
let a = CommandLine.arguments
let fm = FileManager.default
let mom = NSManagedObjectModel(contentsOf: URL(fileURLWithPath: a[1]))!
let src = try Data(contentsOf: URL(fileURLWithPath: a[2])), dst = try Data(contentsOf: URL(fileURLWithPath: a[3]))
func expr(_ f: String) -> Data { try! NSKeyedArchiver.archivedData(withRootObject: NSExpression(format: f), requiringSecureCoding: false) }

struct Mapping { var name: String; var type: String; var source: String; var destination: String; var attributes: [String]; var withExpressions: Bool; var relationships: [(String, String, String)] = []; var policy: String? = nil; var attrKey: [String: String] = [:] }  // policy: migrationPolicyClassName; attrKey: attribute -> source key of its value expression  // relationships: (name, sourceMappingName, sourceKeyPath); sourceMappingName "" means the mapping's own name
func write(_ variant: String, _ dstData: Data, _ mappings: [Mapping], srcPath: String = "Types.xcdatamodeld/Types.xcdatamodel", dstPath: String = "Types.xcdatamodeld/Types 2.xcdatamodel", srcData: Data? = nil, srcObj: Any = "-", dstObj: Any = "-") throws {
    let dir = "\(a[4])/\(variant).xcmappingmodel"
    try fm.createDirectory(atPath: dir, withIntermediateDirectories: true)
    try? fm.removeItem(atPath: dir + "/xcmapping.xml")
    let psc = NSPersistentStoreCoordinator(managedObjectModel: mom)
    try psc.addPersistentStore(ofType: NSXMLStoreType, configurationName: nil, at: URL(fileURLWithPath: dir + "/xcmapping.xml"), options: nil)
    let ctx = NSManagedObjectContext(concurrencyType: .mainQueueConcurrencyType)
    ctx.persistentStoreCoordinator = psc
    let m = NSEntityDescription.insertNewObject(forEntityName: "XDDevMappingModel", into: ctx)
    m.setValue(srcObj, forKey: "sourceModel"); m.setValue(dstObj, forKey: "destinationModel")
    m.setValue(srcPath, forKey: "sourceModelPath"); m.setValue(srcData ?? src, forKey: "sourceModelData")
    m.setValue(dstPath, forKey: "destinationModelPath"); m.setValue(dstData, forKey: "destinationModelData")
    for (i, mp) in mappings.enumerated() {
        let e = NSEntityDescription.insertNewObject(forEntityName: "XDDevEntityMapping", into: ctx)
        e.setValue(m, forKey: "mappingModel")
        e.setValue(mp.name, forKey: "name"); e.setValue(mp.type, forKey: "mappingTypeName"); e.setValue(NSNumber(value: i + 1), forKey: "mappingNumber")
        e.setValue(mp.source, forKey: "sourceName"); e.setValue(mp.destination, forKey: "destinationName"); e.setValue("TRUEPREDICATE", forKey: "sourceFilterPredicateString")
        if let pc = mp.policy { e.setValue(pc, forKey: "migrationPolicyClassName") }
        if mp.withExpressions {
            e.setValue(expr("FUNCTION($manager, 'fetchRequestForSourceEntityNamed:predicateString:', '\(mp.source)', 'TRUEPREDICATE')"), forKey: "sourceExpressionData")
        }
        for at in mp.attributes {
            let x = NSEntityDescription.insertNewObject(forEntityName: "XDDevAttributeMapping", into: ctx)
            x.setValue(e, forKey: "entityMapping"); x.setValue(at, forKey: "name")
            if mp.withExpressions { x.setValue(expr("FUNCTION($source, 'valueForKey:', '\(mp.attrKey[at] ?? at)')"), forKey: "valueExpressionData") }
        }
        for rl in mp.relationships {
            let x = NSEntityDescription.insertNewObject(forEntityName: "XDDevRelationshipMapping", into: ctx)
            x.setValue(e, forKey: "entityMapping"); x.setValue(rl.0, forKey: "name"); x.setValue(rl.1.isEmpty ? mp.name : rl.1, forKey: "sourceMappingName"); x.setValue(rl.2, forKey: "sourceKeyPath")
            if mp.withExpressions { x.setValue(expr("FUNCTION($manager, 'destinationInstancesForSourceRelationshipNamed:sourceInstances:', '\(rl.0)', FUNCTION($source, 'valueForKey:', '\(rl.2)'))"), forKey: "valueExpressionData") }
        }
    }
    try ctx.save()
    print("WROTE \(dir)")
}
// 4.INIX-392, 4.INIX-480: GENMAP_XDPM_DIR=<dir with Full<layer>.src.xpm and .dst.xpm made by xdpmarch.swift> writes Xr<case> variants whose model data are keyed archives of XDPMModel
// (Xcode's legacy model class). genmap itself must not load IDEModelFoundation: its XDDev classes would then replace the plain managed objects and crash on save.
if let dir = ProcessInfo.processInfo.environment["GENMAP_XDPM_DIR"] {
    func attrsOf(_ l: Int) -> [String] { ["i16", "i32", "i64", "dec", "dbl", "flt", "str", "flag", "when", "blob", "uid", "link", "any", "plain"] + (l >= 1 ? ["pid"] : []) }
    func em(_ n: String, _ t: String, _ e: String, _ at: [String], _ rl: [(String, String, String)] = [], src: String? = nil, dst: String? = nil, policy: String? = nil, key: [String: String] = [:]) -> Mapping {
        Mapping(name: n, type: t, source: src ?? e, destination: dst ?? e, attributes: at, withExpressions: true, relationships: rl, policy: policy, attrKey: key)
    }
    // (variant, source archive, destination archive, mappings); Full0.ren is the layer 0 model with the entity Thing named ThingR
    var cases: [(String, String, String, [Mapping])] = []
    // the type of an entity mapping: which of the name, an empty side, a policy class, a rename and a changed value expression decides it (4.INIX-480, run 2)
    cases.append(("TypePolicy", "Full0", "Full0", [em("ThingToThing", "Copy", "Thing", ["str"], policy: "MyPolicy")]))
    cases.append(("TypePolicyUndefined", "Full0", "Full0", [em("ThingToThing", "Undefined", "Thing", ["str"], policy: "MyPolicy")]))
    cases.append(("TypeRenameCopy", "Full0", "Full0.ren", [em("ThingToThingR", "Copy", "Thing", ["str"], dst: "ThingR")]))
    cases.append(("TypeRenameTransform", "Full0", "Full0.ren", [em("ThingToThingR", "Transform", "Thing", ["str"], dst: "ThingR")]))
    cases.append(("TypeRenameUndefined", "Full0", "Full0.ren", [em("ThingToThingR", "Undefined", "Thing", ["str"], dst: "ThingR")]))
    cases.append(("TypeKeyTransform", "Full0", "Full0", [em("ThingToThing", "Transform", "Thing", ["str"], key: ["str": "i16"])]))
    cases.append(("TypeKeyCopy", "Full0", "Full0", [em("ThingToThing", "Copy", "Thing", ["str"], key: ["str": "i16"])]))
    cases.append(("TypeAddCopyName", "Full0", "Full0", [em("ThingToThing", "Copy", "Thing", ["str"], src: "")]))
    cases.append(("TypeRemoveCopyName", "Full0", "Full0", [em("ThingToThing", "Copy", "Thing", [], dst: "")]))
    cases.append(("TypeAddPolicy", "Full0", "Full0", [em("ThingToThing", "Add", "Thing", ["str"], src: "", policy: "MyPolicy")]))
    cases.append(("TypeBothEmpty", "Full0", "Full0", [em("ThingToThing", "Copy", "Thing", [], src: "", dst: "")]))
    cases.append(("TypeMissingSource", "Full0", "Full0", [em("ThingToThing", "Copy", "Nope", ["str"], dst: "Thing")]))
    // the rest of the first run's probes, kept so that the relationship cases can be compared again: all on the layer 1 model
    for (n, smn, kp) in [("Kp", "", "peerOld"), ("Smn", "OtherToOther", "peer")] {
        cases.append(("Rel" + n, "Full1", "Full1", [em("ThingToThing", "Copy", "Thing", ["str"], [("peer", smn, kp)]), em("OtherToOther", "Copy", "Other", ["oid"])]))
    }
    for (n, sf, df, ms) in cases {
        do {
            if let s = fm.contents(atPath: "\(dir)/\(sf).src.xpm"), let d = fm.contents(atPath: "\(dir)/\(df).dst.xpm") { try write("Xr" + n, d, ms, srcData: s) } else { print("NOARCHIVE \(sf) \(df)") }
        } catch { print("genmap failed: \(error)") }
    }
}
let typeNames = ["Copy", "NSCopyEntityMappingType", "NSTransformEntityMappingType"]
let attrs = ["any", "blob", "dbl", "dec", "flag", "flt", "i16", "i32", "i64", "link", "plain", "str", "uid", "when"]
do {
    try write("MapEmpty", dst, [])
    for (i, t) in typeNames.enumerated() { try write("MapType\(i)", dst, [Mapping(name: "ThingToThing", type: t, source: "Thing", destination: "Thing", attributes: [], withExpressions: false)]) }
    print("TYPES \(typeNames)")
    let one = [Mapping(name: "ThingToThing", type: "Copy", source: "Thing", destination: "Thing", attributes: ["str"], withExpressions: true)]
    try write("MapOneAttr", dst, one)
    try write("MapCopy", dst, [Mapping(name: "ThingToThing", type: "Copy", source: "Thing", destination: "Thing", attributes: attrs, withExpressions: true)])
    try write("MapTransform", dst, [Mapping(name: "ThingToThing", type: "Transform", source: "Thing", destination: "Thing", attributes: attrs + ["extra"], withExpressions: true)])
    try write("MapBare", dst, [Mapping(name: "ThingToThing", type: "Copy", source: "Thing", destination: "Thing", attributes: [], withExpressions: false)])
} catch { print("genmap failed: \(error)") }
