// 7.INIX-206: Swift side of the pointer-authentication fixture (class vtable, protocol witness table, closure, Objective-C subclass).
import Foundation

protocol Shape { func area() -> Double }
class Base { func name() -> String { "base" } }
final class Square: Base, Shape {
  let s: Double
  init(_ s: Double) { self.s = s }
  override func name() -> String { "square" }
  func area() -> Double { s * s }
}
final class Obj: NSObject { @objc dynamic func hello() -> String { "obj" } }

let shapes: [Shape] = [Square(2)]
let f: (Int) -> Int = { $0 + 1 }
print(shapes.map { $0.area() }, f(1), Square(1).name(), Obj().hello())
