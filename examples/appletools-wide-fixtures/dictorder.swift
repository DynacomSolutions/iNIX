import CoreData
import Foundation

// Prints the key order of NSDictionary and NSMutableDictionary for many key sets (4.INIX-391), to recover the order in which momc writes VersionInfo.plist.
// Input: one key set per line, keys separated by tabs. Output: `ORDER <mode> <keys in enumeration order, tab separated>`.
let lines = try! String(contentsOfFile: CommandLine.arguments[1], encoding: .utf8).split(separator: "\n").map { $0.split(separator: "\t", omittingEmptySubsequences: false).map(String.init) }
func keys(_ d: NSDictionary) -> String { (d.allKeys as! [String]).joined(separator: "\t") }
for ks in lines {
    let m = NSMutableDictionary(); for k in ks { m[k] = 1 }
    print("ORDER mutable \(keys(m))")
    let c = NSMutableDictionary(capacity: ks.count); for k in ks { c.setValue(1, forKey: k) }
    print("ORDER capacity \(keys(c))")
    let c0 = NSMutableDictionary(capacity: 0); for k in ks { c0.setValue(1, forKey: k) }
    print("ORDER capacity0 \(keys(c0))")
    // momc: entitiesByName (a dictionary made from the entities in some order) is enumerated into a dictionary made with initWithCapacity: count
    let chain = NSMutableDictionary(capacity: ks.count); for k in (m.allKeys as! [String]) { chain.setValue(1, forKey: k) }
    print("ORDER chain \(keys(chain))")
    let imm = NSDictionary(objects: ks.map { _ in 1 as NSNumber }, forKeys: ks as [NSString])
    print("ORDER immutable \(keys(imm))")
    let chainImm = NSMutableDictionary(capacity: ks.count); for k in (imm.allKeys as! [String]) { chainImm.setValue(1, forKey: k) }
    print("ORDER chainimm \(keys(chainImm))")
    let sorted = NSMutableDictionary(); for k in ks.sorted() { sorted[k] = 1 }
    print("ORDER sortedmutable \(keys(sorted))")
    let model = NSManagedObjectModel()
    let ents: [NSEntityDescription] = ks.map { let e = NSEntityDescription(); e.name = $0; return e }
    model.entities = ents
    print("ORDER model \((model.entitiesByName as NSDictionary).allKeys.map { $0 as! String }.joined(separator: "\t"))")
}
