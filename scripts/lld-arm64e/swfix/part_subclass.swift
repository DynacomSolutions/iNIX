// 7.INIX-448 bisect: Swift subclass with an override, a capturing closure and a protocol-typed value used directly.
protocol Shape { func area() -> Int }
class Base { func name() -> String { "base" } }
final class Square: Base, Shape {
  let s: Int
  init(_ s: Int) { self.s = s }
  override func name() -> String { "square" }
  func area() -> Int { s * s }
}
let k = 5
let add: (Int) -> Int = { $0 + k }
let sh: Shape = Square(2)
print("inix448 subclass", add(sh.area()), Square(1).name())
