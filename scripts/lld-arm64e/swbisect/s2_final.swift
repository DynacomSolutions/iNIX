// 7.INIX-429: step 2: final class with a vtable-free method.
final class A { func f() -> Int { 3 } }
print(A().f())
