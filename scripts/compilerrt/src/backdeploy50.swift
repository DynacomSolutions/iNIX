import Foundation

// iOS 12.2 and macOS 10.14.4 have the Swift 5.0 runtime (no concurrency): the driver adds libswiftCompatibility50, 51, DynamicReplacements, Concurrency, 56 and Packs.
dynamic func greeting() -> String { "hello" }

@_dynamicReplacement(for: greeting())
func greetingReplacement() -> String { "replaced" }

print(greeting())
