import Foundation

// Needs a runtime availability check below iOS 16 / macOS 13: the compiler emits a call to __isPlatformVersionAtLeast (compiler-rt).
func describe() -> String {
    if #available(iOS 16, macOS 13, tvOS 16, watchOS 27, *) { return "new" } else { return "old" }
}
print(describe())
