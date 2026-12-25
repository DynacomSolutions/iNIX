// 7.INIX-448: a Swift arm64e program with an Objective-C class, a vtable class, a protocol witness and closures. Prints one line and exits 0 when every pointer authenticates.
import Foundation

protocol Shape { func area() -> Int }
class Base { func name() -> String { "base" } }
final class Square: Base, Shape {
  let s: Int
  init(_ s: Int) { self.s = s }
  override func name() -> String { "square" }
  func area() -> Int { s * s }
}
final class Obj: NSObject { @objc dynamic func hello() -> String { "obj" } }

let k = 5
let add: (Int) -> Int = { $0 + k }
let shapes: [Shape] = [Square(2)]
let o = Obj()
let viaObjC = o.perform(NSSelectorFromString("hello"))?.takeUnretainedValue() as? String ?? "nil"
print("inix448", shapes.map { $0.area() }.map(add), Square(1).name(), o.hello(), viaObjC, NSStringFromClass(Obj.self))
