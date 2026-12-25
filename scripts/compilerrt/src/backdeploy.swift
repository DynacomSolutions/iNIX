import Foundation

// Concurrency and parameter packs: below the Swift 5.5 / 5.9 runtimes the driver links libswiftCompatibility56, ...Concurrency, ...Packs (and 50/51 lower down).
func count<each T>(_ items: repeat each T) -> Int { MemoryLayout<(repeat each T)>.size }

actor Counter {
    var n = 0
    func bump() -> Int { n += 1; return n }
}

let counter = Counter()
let value = await Task { await counter.bump() }.value
print(value, count(1, "a"))
