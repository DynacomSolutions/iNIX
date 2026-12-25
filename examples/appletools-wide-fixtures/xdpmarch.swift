import Foundation
import ObjectiveC

// Writes keyed archives of XDPMModel objects (Xcode's legacy model class, IDEModelFoundation) for genmap.swift (4.INIX-392, 4.INIX-480).
// Usage: xdpmarch <IDEModelFoundation binary> <out dir> <layer 0...3>; makes Full<layer>.src.xpm and Full<layer>.dst.xpm. Needs DYLD_FRAMEWORK_PATH to Xcode's frameworks.
// The model is set up through the setters Xcode's own editor calls, so the archive carries what Xcode saves: real attribute types, inverse relationships (layer 1),
// a parent entity (1), attribute options (2), compound indexes and uniqueness constraints (3). Every layer is a separate process: a setter that rejects its argument raises an
// Objective-C exception, which Swift cannot catch, and the lower layers must survive.
setvbuf(stdout, nil, _IONBF, 0)
let a = CommandLine.arguments
let layer = Int(a[3]) ?? 0
if dlopen(a[1], RTLD_NOW) == nil { print("DLOPEN failed: \(String(cString: dlerror()))") }
try? FileManager.default.createDirectory(atPath: a[2], withIntermediateDirectories: true)
typealias NewRel = @convention(c) (AnyObject, Selector, NSString, AnyObject?, Bool) -> AnyObject?
func call(_ o: NSObject, _ s: String, _ arg: AnyObject? = nil) -> NSObject? {
    let sel = NSSelectorFromString(s)
    if !o.responds(to: sel) { print("NORESPOND \(type(of: o)) \(s)"); return nil }
    let r = arg == nil ? o.perform(sel) : o.perform(sel, with: arg)
    return r?.takeUnretainedValue() as? NSObject
}
func set(_ o: NSObject, _ key: String, _ v: Any?) { print("SET \(type(of: o)).\(key)"); o.setValue(v, forKey: key) }
func get(_ o: NSObject, _ key: String) -> String { "\(o.value(forKey: key) ?? "nil")" }
func model(_ thingName: String = "Thing") -> NSObject {
    let cls = NSClassFromString("XDPMModel") as AnyObject
    let m = cls.perform(NSSelectorFromString("alloc")).takeUnretainedValue().perform(NSSelectorFromString("initWithName:"), with: "Full").takeUnretainedValue() as! NSObject
    func entity(_ n: String) -> NSObject {
        let before = m.value(forKeyPath: "entities.@count") as? Int ?? 0
        let e = call(m, "newEntityWithName:", n as NSString)!
        if (m.value(forKeyPath: "entities.@count") as? Int ?? 0) == before { _ = call(m, "addEntity:", e) }
        return e
    }
    func attr(_ e: NSObject, _ n: String, _ type: Int) -> NSObject {
        let x = call(e, "newAttributeWithName:", n as NSString)!
        set(x, "attributeType", NSNumber(value: type))
        set(x, "isOptional", NSNumber(value: false))
        print("ATTR \(get(e, "name")).\(n) type=\(get(x, "attributeType")) \(get(x, "attributeTypeAsString")) optional=\(get(x, "isOptional"))")
        return x
    }
    let thing = entity(thingName)
    let types: [(String, Int)] = [("i16", 100), ("i32", 200), ("i64", 300), ("dec", 400), ("dbl", 500), ("flt", 600), ("str", 700), ("flag", 800), ("when", 900), ("blob", 1000), ("uid", 1100), ("link", 1200), ("any", 1800), ("plain", 700)]
    var at: [String: NSObject] = [:]
    for (n, t) in types { at[n] = attr(thing, n, t) }
    for n in ["dec", "str", "when", "blob", "uid", "link", "any", "plain"] { set(at[n]!, "isOptional", NSNumber(value: true)) }
    let other = entity("Other")
    _ = attr(other, "oid", 700)
    if layer >= 1 {
        let parent = entity("Parent")
        _ = attr(parent, "pid", 200)
        set(parent, "isAbstract", NSNumber(value: true))
        set(thing, "parentEntity", parent)
        let sel = NSSelectorFromString("newRelationshipWithName:toDestination:isToMany:")
        let peer = unsafeBitCast(class_getMethodImplementation(type(of: thing), sel), to: NewRel.self)(thing, sel, "peer" as NSString, other, false) as! NSObject
        let things = unsafeBitCast(class_getMethodImplementation(type(of: other), sel), to: NewRel.self)(other, sel, "things" as NSString, thing, true) as! NSObject
        set(peer, "inverseRelationship", things); set(things, "inverseRelationship", peer)
        print("REL peer inverse=\(get(peer, "inverseRelationship")) dest=\(get(peer, "destinationEntity")) min=\(get(peer, "minCount")) max=\(get(peer, "maxCount")) rule=\(get(peer, "deleteRuleAsString"))")
        print("REL things inverse=\(get(things, "inverseRelationship")) min=\(get(things, "minCount")) max=\(get(things, "maxCount"))")
        print("PARENT \(get(thing, "parentEntity"))")
    }
    if layer >= 2 {
        set(at["str"]!, "defaultValueAsString", "d"); set(at["str"]!, "minValueString", "1"); set(at["str"]!, "maxValueString", "9"); set(at["str"]!, "regularExpressionString", "[a-z]+")
        set(at["i16"]!, "defaultValueAsString", "7"); set(at["i16"]!, "minValueString", "0"); set(at["i16"]!, "maxValueString", "100")
        set(at["blob"]!, "allowsExternalBinaryDataStorage", NSNumber(value: true))
        set(at["i32"]!, "isIndexed", NSNumber(value: true))
        set(at["plain"]!, "isTransient", NSNumber(value: true))
        set(at["any"]!, "valueTransformerName", "NSSecureUnarchiveFromData")
        set(at["dbl"]!, "userInfo", ["k": "v"] as NSDictionary)
        set(at["flt"]!, "versionHashModifier", "mod")
        set(thing, "versionHashModifier", "emod")
    }
    if layer >= 3 {
        set(thing, "compoundIndexes", [["i16", "i32"]] as NSArray)
        set(thing, "uniquenessConstraints", [["i64"]] as NSArray)
        print("INDEX \(get(thing, "compoundIndexes")) UNIQUE \(get(thing, "uniquenessConstraints"))")
    }
    print("XDPM layer=\(layer) entities=\(m.value(forKeyPath: "entities.@count") ?? "?") thingProps=\(thing.value(forKeyPath: "entityProperties.@count") ?? "?")")
    return m
}
for (suffix, file, tn) in [("src", "Full\(layer)", "Thing"), ("dst", "Full\(layer)", "Thing"), ("dst", "Full\(layer).ren", "ThingR")] where layer == 0 || tn == "Thing" {
    let data = try NSKeyedArchiver.archivedData(withRootObject: model(tn), requiringSecureCoding: false)
    try data.write(to: URL(fileURLWithPath: "\(a[2])/\(file).\(suffix).xpm")); print("WROTE \(file).\(suffix).xpm \(data.count)")
}
