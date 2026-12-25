import CCore
import CxxKit
import ObjCKit

public func mixedReport() -> String {
    var counter = cxxkit.Counter()
    counter.bump(Int32(ccore_add(2, 3)))
    return "\(OKGreeter.greeting(for: "swift")) \(String(counter.label()))"
}
