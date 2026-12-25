import CoreData
import Foundation
import ObjectiveC

// Dumps Xcode's XDDevMappingModel (4.INIX-392): every entity with all its properties (transient, optional, type, destination, user info) and the Objective-C methods of the XDDev* classes.
// Usage: mapclab <XDDevMappingModel.mom>
let mom = NSManagedObjectModel(contentsOf: URL(fileURLWithPath: CommandLine.arguments[1]))!
for n in mom.entitiesByName.keys.sorted() {
    let e = mom.entitiesByName[n]!
    print("ENTITY \(n) class=\(e.managedObjectClassName ?? "-") super=\(e.superentity?.name ?? "-") abstract=\(e.isAbstract) userInfo=\(e.userInfo ?? [:])")
    for p in e.properties.sorted(by: { $0.name < $1.name }) {
        var d = "  PROP \(p.name) transient=\(p.isTransient) optional=\(p.isOptional) userInfo=\(p.userInfo ?? [:])"
        if let a = p as? NSAttributeDescription { d += " attr=\(a.attributeType.rawValue) default=\(String(describing: a.defaultValue)) transformer=\(a.valueTransformerName ?? "-")" }
        if let r = p as? NSRelationshipDescription { d += " rel->\(r.destinationEntity?.name ?? "-") inverse=\(r.inverseRelationship?.name ?? "-") toMany=\(r.isToMany) min=\(r.minCount) max=\(r.maxCount) delete=\(r.deleteRule.rawValue)" }
        print(d)
    }
}
let ide = CommandLine.arguments[2]
if dlopen(ide, RTLD_NOW) == nil { print("DLOPEN failed: \(String(cString: dlerror()))") }
var cnt: UInt32 = 0
if let names = objc_copyClassNamesForImage(ide, &cnt) {
    for i in 0..<Int(cnt) {
        let cn = String(cString: names[i])
        guard cn.hasPrefix("XDPM") || cn.hasPrefix("CDM") || cn.hasPrefix("XDDev"), let c = NSClassFromString(cn) else { continue }
        print("CLASS \(cn) super=\(class_getSuperclass(c).map { NSStringFromClass($0) } ?? "-")")
        var n: UInt32 = 0
        if let iv = class_copyIvarList(c, &n) { for j in 0..<Int(n) { print("  IVAR \(cn).\(String(cString: ivar_getName(iv[j])!)) \(String(cString: ivar_getTypeEncoding(iv[j])!))") } }
        for (meta, kind) in [(object_getClass(c) as AnyClass?, "+"), (c as AnyClass?, "-")] {
            guard let meta = meta, let ms = class_copyMethodList(meta, &n) else { continue }
            for j in 0..<Int(n) { print("  METHOD \(kind)[\(cn) \(NSStringFromSelector(method_getName(ms[j])))]") }
        }
    }
}
