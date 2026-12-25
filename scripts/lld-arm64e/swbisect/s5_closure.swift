// 7.INIX-429: step 5: closure.
let k = 5
let f: (Int) -> Int = { $0 + k }
print(f(1))
