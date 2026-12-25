// 7.INIX-429: step 3: open class with a vtable and an override.
class B { func f() -> Int { 1 } }
class C: B { override func f() -> Int { 2 } }
let b: B = C()
print(b.f())
