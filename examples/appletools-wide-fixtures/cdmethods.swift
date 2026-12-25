import CoreData
import Foundation

// Lists the Objective-C methods and ivars of the Core Data description classes with their offsets in CoreData (4.INIX-391), so lldb can disassemble the hash code.
var info = Dl_info()
let anchor = unsafeBitCast(method_getImplementation(class_getInstanceMethod(NSEntityDescription.self, NSSelectorFromString("name"))!), to: UInt.self)
dladdr(UnsafeRawPointer(bitPattern: anchor), &info)
let b = UInt(bitPattern: info.dli_fbase)
print("BASE \(String(b, radix: 16)) \(String(cString: info.dli_fname))")
for cn in ["NSPropertyDescription", "NSAttributeDescription", "NSRelationshipDescription", "NSFetchedPropertyDescription", "NSDerivedAttributeDescription", "NSExpressionDescription", "NSEntityDescription", "NSManagedObjectModel"] {
    guard let c = NSClassFromString(cn) else { continue }
    var n: UInt32 = 0
    if let iv = class_copyIvarList(c, &n) {
        for i in 0..<Int(n) { print("IVAR \(cn) \(String(cString: ivar_getName(iv[i])!)) \(ivar_getOffset(iv[i])) \(String(cString: ivar_getTypeEncoding(iv[i]) ?? UnsafePointer(bitPattern: 1)!))") }
    }
    if let ms = class_copyMethodList(c, &n) {
        for i in 0..<Int(n) {
            let imp = UInt(bitPattern: method_getImplementation(ms[i]))
            print("METHOD \(cn) \(NSStringFromSelector(method_getName(ms[i]))) \(String(imp - b, radix: 16))")
        }
    }
}
