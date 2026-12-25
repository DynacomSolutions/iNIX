// 7.INIX-429: step 4: protocol witness table.
protocol P { func g() -> Int }
struct S: P { func g() -> Int { 4 } }
let p: P = S()
print(p.g())
