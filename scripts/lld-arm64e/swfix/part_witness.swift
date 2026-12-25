// 7.INIX-448 bisect: a protocol witness used through an array (swift_getWitnessTable for Array<Shape>), no Objective-C, no closure variable.
protocol Shape { func area() -> Int }
final class Square: Shape { func area() -> Int { 4 } }
let shapes: [Shape] = [Square()]
print("inix448 witness", shapes.map { $0.area() })
