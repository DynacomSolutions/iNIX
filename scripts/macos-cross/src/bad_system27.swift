import System

// Negative test: unguarded use of a macOS 27 API. Must fail with a macOS 26 deployment target or SDK.
let st = try Stat(FilePath("/"))
print(st.size)
