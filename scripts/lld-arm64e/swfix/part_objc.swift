// 7.INIX-448 bisect: an NSObject subclass called through perform(_:), plus the class name.
import Foundation
final class Obj: NSObject { @objc dynamic func hello() -> String { "obj" } }
let o = Obj()
print("inix448 objc", o.hello(), o.perform(NSSelectorFromString("hello"))?.takeUnretainedValue() as? String ?? "nil", NSStringFromClass(Obj.self))
