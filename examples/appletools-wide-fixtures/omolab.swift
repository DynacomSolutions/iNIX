import CoreData
import Foundation

// 4.INIX-391: asks Core Data for the optimised encoding (.omo) of compiled models, and prints its own description of the layout.
// Usage: omolab <model.mom>... ; prints `OMO <path> <variant> <sha256 or error> <size>` and the bytes of the first variant as `OMOHEX`.
import CryptoKit
func sha(_ d: Data) -> String { SHA256.hash(data: d).map { String(format: "%02x", $0) }.joined() }
let cls: AnyObject = NSManagedObjectModel.self
let dbg = NSSelectorFromString("_debugOptimizedModelLayout")
if cls.responds(to: dbg) { print("LAYOUT begin"); let r = cls.perform(dbg); print("LAYOUT result \(String(describing: r?.takeUnretainedValue()))"); print("LAYOUT end") }
for path in CommandLine.arguments.dropFirst() {
    guard let m = NSManagedObjectModel(contentsOf: URL(fileURLWithPath: path)) else { print("OMO \(path) load-failed"); continue }
    let enc = NSSelectorFromString("_optimizedEncoding:")
    var err: NSError? = nil
    let r = withUnsafeMutablePointer(to: &err) { p -> Unmanaged<AnyObject>? in
        typealias F = @convention(c) (AnyObject, Selector, UnsafeMutablePointer<NSError?>?) -> Unmanaged<AnyObject>?
        let f = unsafeBitCast(m.method(for: enc), to: F.self)
        return f(m, enc, p)
    }
    if let d = r?.takeUnretainedValue() as? Data { print("OMO \(path) plain \(sha(d)) \(d.count)"); print("OMOHEX \(path) \(d.map { String(format: "%02x", $0) }.joined())") }
    else { print("OMO \(path) plain error \(String(describing: err))") }
}
